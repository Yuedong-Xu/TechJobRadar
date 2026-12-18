"""Load one landed raw file (one board, one run) into core.companies and core.jobs.

The database keeps only each posting's current state (PLAN.md §3): a load inserts postings
seen for the first time and overwrites the fields of postings seen before.

- Each file is loaded in one transaction, so it is applied completely or not at all.
- A file is skipped if its board already has this run or a later one, so loading the same
  file twice changes nothing (CLAUDE.md rule 2), and an older file can't undo a newer one.
- Every time stored comes from the file's fetched_at, never from the clock, so loading the
  same files again gives the same tables.

Closing is conservative (CLAUDE.md rule 3):
- A failed or not_found fetch changes no posting.
- An open posting missing from a successful run gets one miss; at MISSES_TO_CLOSE misses in
  a row it is closed. Being seen again resets the count, and reopens it if it was closed.
- A board that suddenly returns no postings while SUSPICIOUS_MIN_OPEN or more are open is
  suspicious: nothing changes and a warning is logged. Only an empty board that stays empty
  for SUSPICIOUS_HOLD is believed, and then its postings start counting misses.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

import psycopg

from techjobradar.connectors import CONNECTORS
from techjobradar.normalize.postings import InvalidPosting, Posting, read_posting

logger = logging.getLogger(__name__)

MISSES_TO_CLOSE = 2  # successful runs in a row without a posting before it closes
SUSPICIOUS_MIN_OPEN = 5  # open postings from which a sudden empty board is suspicious
SUSPICIOUS_HOLD = timedelta(hours=24)  # how long an empty board must stay empty to be believed

Outcome = Literal["loaded", "skipped", "fetch_failed", "suspicious_empty"]

# Insert a posting seen for the first time; overwrite the fields of one seen before.
# first_seen_at is set only by the INSERT, so it keeps the time the posting was first seen.
# A posting seen again is open with no misses, even if it had been closed.
UPSERT_JOB = """
    INSERT INTO core.jobs (
        company_id, source_job_id, title, location, department, employment_type,
        workplace_type, url, posted_at, in_canada, in_ontario, remote, in_gta, company_name,
        start_term, duration_months, pay_low, pay_high, pay_currency, pay_period, skills,
        status, first_seen_at, last_seen_at
    )
    VALUES (
        %(company_id)s, %(source_job_id)s, %(title)s, %(location)s, %(department)s,
        %(employment_type)s, %(workplace_type)s, %(url)s, %(posted_at)s,
        %(in_canada)s, %(in_ontario)s, %(remote)s, %(in_gta)s, %(company_name)s,
        %(start_term)s, %(duration_months)s,
        %(pay_low)s, %(pay_high)s, %(pay_currency)s, %(pay_period)s, %(skills)s,
        'open', %(seen_at)s, %(seen_at)s
    )
    ON CONFLICT (company_id, source_job_id) DO UPDATE SET
        title = EXCLUDED.title,
        location = EXCLUDED.location,
        department = EXCLUDED.department,
        employment_type = EXCLUDED.employment_type,
        workplace_type = EXCLUDED.workplace_type,
        url = EXCLUDED.url,
        posted_at = EXCLUDED.posted_at,
        in_canada = EXCLUDED.in_canada,
        in_ontario = EXCLUDED.in_ontario,
        remote = EXCLUDED.remote,
        in_gta = EXCLUDED.in_gta,
        start_term = EXCLUDED.start_term,
        duration_months = EXCLUDED.duration_months,
        pay_low = EXCLUDED.pay_low,
        pay_high = EXCLUDED.pay_high,
        pay_currency = EXCLUDED.pay_currency,
        pay_period = EXCLUDED.pay_period,
        skills = EXCLUDED.skills,
        company_name = EXCLUDED.company_name,
        last_seen_at = EXCLUDED.last_seen_at,
        status = 'open',
        closed_at = NULL,
        missed_runs = 0
"""


@dataclass(frozen=True)
class LoadResult:
    """What loading one file did, for the command's summary."""

    company: str
    source: str
    run_id: str
    outcome: Outcome
    postings: int = 0  # valid postings in the response
    skipped_jobs: int = 0  # jobs left out: no id or title, or an id repeated in the response
    new: int = 0  # postings seen for the first time
    reopened: int = 0  # closed postings seen again
    missed: int = 0  # open postings missing from this run (closed ones included)
    closed: int = 0  # postings closed by this run
    open: int = 0  # the board's open postings after the load


def load_envelope(conn: psycopg.Connection, envelope: dict[str, Any]) -> LoadResult:
    """Load one landed file (an envelope from landing.read_landed) in one transaction.

    conn must be in autocommit mode (connect(autocommit=True)), so the transaction() block
    below is a real transaction: it commits when the block ends and rolls back on an error.
    """
    run_id, source, name = envelope["run_id"], envelope["source"], envelope["company"]
    seen_at = datetime.fromisoformat(envelope["fetched_at"])
    with conn.transaction():
        company_id, last_run_id, empty_since = _lock_company(conn, source, envelope["token"], name)
        if last_run_id is not None and run_id <= last_run_id:  # run ids sort by time
            logger.info("skipped: this run or a later one is already loaded")
            return LoadResult(name, source, run_id, "skipped")

        if envelope["status"] not in ("success", "empty"):  # failed or not_found
            _finish(conn, company_id, envelope, empty_since)
            logger.info("fetch failed; no posting changed", extra={"status": envelope["status"]})
            return LoadResult(
                name, source, run_id, "fetch_failed", open=_count_open(conn, company_id)
            )

        postings, skipped_jobs = _read_postings(source, envelope["payload"])
        stored = _stored_statuses(conn, company_id)
        open_before = sum(1 for status in stored.values() if status == "open")

        if postings:
            empty_since = None  # postings are back, so any suspicious empty is over
        elif open_before >= SUSPICIOUS_MIN_OPEN:
            empty_since = empty_since or seen_at
            if seen_at - empty_since < SUSPICIOUS_HOLD:
                _finish(conn, company_id, envelope, empty_since)
                logger.warning(
                    "suspicious empty: no postings, so none closed",
                    extra={"open": open_before, "empty_since": empty_since},
                )
                return LoadResult(name, source, run_id, "suspicious_empty", open=open_before)
            # Empty for SUSPICIOUS_HOLD already: believe it; the misses below start counting.

        with conn.cursor() as cursor:
            cursor.executemany(UPSERT_JOB, [_row(company_id, p, seen_at) for p in postings])
        seen_ids = [p.source_job_id for p in postings]
        missed, closed = _count_misses(conn, company_id, seen_ids, seen_at)
        _finish(conn, company_id, envelope, empty_since)
        open_now = _count_open(conn, company_id)

    result = LoadResult(
        name,
        source,
        run_id,
        "loaded",
        postings=len(postings),
        skipped_jobs=skipped_jobs,
        new=sum(1 for p in postings if p.source_job_id not in stored),
        reopened=sum(1 for p in postings if stored.get(p.source_job_id) == "closed"),
        missed=missed,
        closed=closed,
        open=open_now,
    )
    logger.info(
        "loaded",
        extra={"new": result.new, "reopened": result.reopened, "closed": result.closed},
    )
    return result


def _lock_company(
    conn: psycopg.Connection, source: str, token: str, name: str
) -> tuple[int, str | None, datetime | None]:
    """Return the board's company_id, last loaded run and empty_since, adding it if it's new.

    FOR UPDATE locks the board's row until the transaction ends. Two loads of the same board
    therefore can't overlap: the second one waits, then sees the first one's run and skips.
    """
    conn.execute(
        "INSERT INTO core.companies (source, board_token, name) VALUES (%s, %s, %s)"
        " ON CONFLICT (source, lower(board_token)) DO NOTHING",
        (source, token, name),
    )
    row = conn.execute(
        "SELECT company_id, last_run_id, empty_since FROM core.companies"
        " WHERE source = %s AND lower(board_token) = lower(%s) FOR UPDATE",
        (source, token),
    ).fetchone()
    assert row is not None  # the INSERT above guarantees the row exists
    return row[0], row[1], row[2]


def _read_postings(source: str, payload: Any) -> tuple[list[Posting], int]:
    """Return the valid postings in a response, and how many jobs were left out.

    A job without an id or title, or repeating an id seen earlier in the same response, is
    left out and logged with the reason, so nothing is dropped silently (CLAUDE.md rule 8).
    """
    postings: dict[str, Posting] = {}
    skipped = 0
    for position, job in enumerate(CONNECTORS[source].extract_jobs(payload)):
        try:
            posting = read_posting(source, job)
        except InvalidPosting as error:
            reason = str(error)
        else:
            if posting.source_job_id not in postings:
                postings[posting.source_job_id] = posting
                continue
            reason = f"repeats id {posting.source_job_id}"
        skipped += 1
        logger.warning("skipped a job", extra={"position": position, "reason": reason})
    return list(postings.values()), skipped


def _stored_statuses(conn: psycopg.Connection, company_id: int) -> dict[str, str]:
    """Return {source_job_id: status} for every posting already stored for a board."""
    rows = conn.execute(
        "SELECT source_job_id, status FROM core.jobs WHERE company_id = %s", (company_id,)
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def _count_misses(
    conn: psycopg.Connection, company_id: int, seen_ids: list[str], seen_at: datetime
) -> tuple[int, int]:
    """Give every open posting missing from this run one more miss, then close those with
    MISSES_TO_CLOSE misses, at this run's fetch time. Return (postings missed, closed).
    """
    missed = conn.execute(
        "UPDATE core.jobs SET missed_runs = missed_runs + 1"
        " WHERE company_id = %s AND status = 'open' AND NOT source_job_id = ANY(%s::text[])",
        (company_id, seen_ids),
    ).rowcount
    closed = conn.execute(
        "UPDATE core.jobs SET status = 'closed', closed_at = %s"
        " WHERE company_id = %s AND status = 'open' AND missed_runs >= %s",
        (seen_at, company_id, MISSES_TO_CLOSE),
    ).rowcount
    return missed, closed


def _finish(
    conn: psycopg.Connection,
    company_id: int,
    envelope: dict[str, Any],
    empty_since: datetime | None,
) -> None:
    """Record that this run is loaded for the board: its latest name and token spelling, and
    what the fetch found (status and time), failed fetches included, for the Health page.
    """
    conn.execute(
        "UPDATE core.companies"
        " SET name = %s, board_token = %s, last_run_id = %s, empty_since = %s,"
        "     last_status = %s, last_fetched_at = %s"
        " WHERE company_id = %s",
        (
            envelope["company"],
            envelope["token"],
            envelope["run_id"],
            empty_since,
            envelope["status"],
            datetime.fromisoformat(envelope["fetched_at"]),
            company_id,
        ),
    )


def _count_open(conn: psycopg.Connection, company_id: int) -> int:
    """Return how many of a board's postings are open."""
    row = conn.execute(
        "SELECT count(*) FROM core.jobs WHERE company_id = %s AND status = 'open'", (company_id,)
    ).fetchone()
    return row[0] if row else 0


def _row(company_id: int, posting: Posting, seen_at: datetime) -> dict[str, Any]:
    """Return the query parameters for one posting."""
    return {
        "company_id": company_id,
        "source_job_id": posting.source_job_id,
        "title": posting.title,
        "location": posting.location,
        "department": posting.department,
        "employment_type": posting.employment_type,
        "workplace_type": posting.workplace_type,
        "url": posting.url,
        "posted_at": posting.posted_at,
        "in_canada": posting.in_canada,
        "in_ontario": posting.in_ontario,
        "remote": posting.remote,
        "in_gta": posting.in_gta,
        "start_term": posting.start_term,
        "duration_months": posting.duration_months,
        "pay_low": posting.pay.low if posting.pay else None,
        "pay_high": posting.pay.high if posting.pay else None,
        "pay_currency": posting.pay.currency if posting.pay else None,
        "pay_period": posting.pay.period if posting.pay else None,
        "skills": posting.skills,  # a Python list becomes a PostgreSQL text[]
        "company_name": posting.company_name,
        "seen_at": seen_at,
    }
