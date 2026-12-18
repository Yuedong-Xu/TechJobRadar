"""Prove the loader stores each posting's current state, and that loading is idempotent.

Most tests build landed files (envelopes) in memory for one Greenhouse board, Acme, and load
them into the test database (the db fixture in conftest.py). The SimplifyJobs and Workable
sections near the end build their own.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest

from techjobradar.load.loader import load_envelope
from techjobradar.ops.runs import new_run_id

T0 = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures"


def job(number: int, title: str = "Data Engineer") -> dict[str, Any]:
    """A Greenhouse job with only the fields the loader reads."""
    return {
        "id": number,
        "title": title,
        "location": {"name": "Toronto, ON"},
        "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{number}",
    }


def envelope(
    jobs: list[Any], *, hour: int = 0, token: str = "acme", status: str | None = None
) -> dict[str, Any]:
    """A landed file for Acme's Greenhouse board, fetched `hour` hours after T0.

    status defaults to what fetch would say: success, or empty when there are no jobs.
    A failed or not_found file has no payload, as landing.py saves it.
    """
    fetched_at = T0 + timedelta(hours=hour)
    status = status or ("success" if jobs else "empty")
    http_status = {"failed": 500, "not_found": 404}.get(status, 200)
    fetched = http_status == 200
    return {
        "run_id": new_run_id(fetched_at),
        "company": "Acme",
        "source": "greenhouse",
        "token": token,
        "url": f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
        "fetched_at": fetched_at.isoformat(),
        "status": status,
        "http_status": http_status,
        "job_count": len(jobs) if fetched else None,
        "error": None if fetched else f"HTTP {http_status}",
        "payload": {"jobs": jobs, "meta": {"total": len(jobs)}} if fetched else None,
    }


def jobs_table(db: psycopg.Connection) -> list[tuple[Any, ...]]:
    """Return (id, title, status, first seen, last seen) for every stored posting."""
    query = (
        "SELECT source_job_id, title, status, first_seen_at, last_seen_at"
        " FROM core.jobs ORDER BY job_id"
    )
    return db.execute(query).fetchall()


def snapshot(db: psycopg.Connection) -> list[list[tuple[Any, ...]]]:
    """Return every row of both tables, to compare whole database states."""
    return [
        db.execute("SELECT * FROM core.companies ORDER BY company_id").fetchall(),
        db.execute("SELECT * FROM core.jobs ORDER BY job_id").fetchall(),
    ]


def test_a_first_load_opens_every_posting(db: psycopg.Connection) -> None:
    result = load_envelope(db, envelope([job(1), job(2), job(3)]))

    assert (result.outcome, result.postings, result.new, result.open) == ("loaded", 3, 3, 3)
    assert jobs_table(db) == [
        ("1", "Data Engineer", "open", T0, T0),
        ("2", "Data Engineer", "open", T0, T0),
        ("3", "Data Engineer", "open", T0, T0),
    ]


def test_loading_the_same_file_twice_leaves_identical_tables(db: psycopg.Connection) -> None:
    file = envelope([job(1), job(2)])
    load_envelope(db, file)
    before = snapshot(db)

    result = load_envelope(db, file)

    assert result.outcome == "skipped"
    assert snapshot(db) == before


def test_a_second_run_with_the_same_postings_changes_only_last_seen(
    db: psycopg.Connection,
) -> None:
    load_envelope(db, envelope([job(1), job(2)], hour=0))

    result = load_envelope(db, envelope([job(1), job(2)], hour=1))

    assert (result.outcome, result.new, result.open) == ("loaded", 0, 2)
    one_hour_later = T0 + timedelta(hours=1)
    assert jobs_table(db) == [
        ("1", "Data Engineer", "open", T0, one_hour_later),
        ("2", "Data Engineer", "open", T0, one_hour_later),
    ]


def test_a_changed_field_is_overwritten_with_the_latest_value(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1, "Data Engineer")], hour=0))

    load_envelope(db, envelope([job(1, "Senior Data Engineer")], hour=1))

    # Still one row, now with the new title; no history is kept.
    assert jobs_table(db) == [("1", "Senior Data Engineer", "open", T0, T0 + timedelta(hours=1))]


def test_an_older_file_after_a_newer_one_is_skipped(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1), job(2)], hour=1))
    before = snapshot(db)

    result = load_envelope(db, envelope([job(1)], hour=0))

    assert result.outcome == "skipped"
    assert snapshot(db) == before


def test_bad_jobs_are_left_out_and_logged(
    db: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    jobs = [job(1), {"title": "No id"}, job(1, "Same id again"), {"id": 2, "title": " "}]

    result = load_envelope(db, envelope(jobs))

    assert (result.postings, result.skipped_jobs, result.new) == (1, 3, 1)
    assert jobs_table(db) == [("1", "Data Engineer", "open", T0, T0)]  # the first one wins
    skipped = [(r.position, r.reason) for r in caplog.records if r.message == "skipped a job"]
    assert skipped == [(1, "no id"), (2, "repeats id 1"), (3, "no title")]


def test_where_a_posting_is_is_stored_and_overwritten(db: psycopg.Connection) -> None:
    query = "SELECT in_canada, in_ontario, remote FROM core.jobs"
    load_envelope(db, envelope([job(1)], hour=0))  # Toronto, ON

    assert db.execute(query).fetchall() == [(True, True, False)]

    # The posting moves: now remote, open in the US and, through an office, in Canada.
    moved = {**job(1), "location": {"name": "Remote US"}, "offices": [{"name": "Remote Canada"}]}
    load_envelope(db, envelope([moved], hour=1))

    assert db.execute(query).fetchall() == [(True, False, True)]


def test_a_token_spelled_differently_is_the_same_board(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1)], hour=0, token="Acme"))

    load_envelope(db, envelope([job(1)], hour=1, token="acme"))

    companies = db.execute("SELECT board_token FROM core.companies").fetchall()
    assert companies == [("acme",)]  # one board, under the latest spelling
    assert len(jobs_table(db)) == 1


# Closing is conservative (CLAUDE.md rule 3).


def states(db: psycopg.Connection) -> list[tuple[str, str, int]]:
    """Return (id, status, missed runs) for every stored posting."""
    query = "SELECT source_job_id, status, missed_runs FROM core.jobs ORDER BY job_id"
    return db.execute(query).fetchall()


def load_runs(db: psycopg.Connection, *runs: list[int]) -> None:
    """Load one file per list of job numbers, an hour apart, starting at T0."""
    for hour, numbers in enumerate(runs):
        load_envelope(db, envelope([job(number) for number in numbers], hour=hour))


def test_a_posting_closes_only_after_two_misses_in_a_row(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1), job(2)], hour=0))

    first_miss = load_envelope(db, envelope([job(1)], hour=1))

    assert (first_miss.missed, first_miss.closed) == (1, 0)
    assert states(db) == [("1", "open", 0), ("2", "open", 1)]

    second_miss = load_envelope(db, envelope([job(1)], hour=2))

    assert (second_miss.missed, second_miss.closed, second_miss.open) == (1, 1, 1)
    assert states(db) == [("1", "open", 0), ("2", "closed", 2)]
    closed_at = db.execute("SELECT closed_at FROM core.jobs WHERE source_job_id = '2'")
    assert closed_at.fetchone() == (T0 + timedelta(hours=2),)


@pytest.mark.parametrize("status", ["failed", "not_found"])
def test_a_failed_fetch_neither_counts_nor_resets_a_miss(
    db: psycopg.Connection, status: str
) -> None:
    load_runs(db, [1, 2], [1])  # job 2 has missed one run

    result = load_envelope(db, envelope([], hour=2, status=status))

    assert result.outcome == "fetch_failed"
    assert states(db) == [("1", "open", 0), ("2", "open", 1)]  # nothing changed
    load_envelope(db, envelope([job(1)], hour=3))  # the next successful run misses it again
    assert states(db) == [("1", "open", 0), ("2", "closed", 2)]


def test_a_posting_seen_again_starts_its_count_over(db: psycopg.Connection) -> None:
    load_runs(db, [1, 2], [1], [1, 2], [1])

    assert states(db) == [("1", "open", 0), ("2", "open", 1)]  # two misses, but not in a row


def test_a_closed_posting_that_comes_back_is_reopened(db: psycopg.Connection) -> None:
    load_runs(db, [1, 2], [1], [1])  # job 2 closes at hour 2

    result = load_envelope(db, envelope([job(1), job(2)], hour=3))

    assert (result.new, result.reopened) == (0, 1)
    query = (
        "SELECT status, closed_at, missed_runs, first_seen_at"
        " FROM core.jobs WHERE source_job_id = '2'"
    )
    assert db.execute(query).fetchone() == ("open", None, 0, T0)  # first seen time kept


def test_loading_a_file_twice_cannot_count_a_miss_twice(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1), job(2)], hour=0))
    file = envelope([job(1)], hour=1)

    load_envelope(db, file)
    load_envelope(db, file)  # the same file again, as a repeated delivery would do

    assert states(db) == [("1", "open", 0), ("2", "open", 1)]  # one miss, not two


def test_a_sudden_empty_closes_nothing_for_24_hours(
    db: psycopg.Connection, caplog: pytest.LogCaptureFixture
) -> None:
    load_envelope(db, envelope([job(n) for n in range(1, 6)], hour=0))  # 5 open

    for hour in (1, 24):  # empty from hour 1; at hour 24 that is only 23 hours
        result = load_envelope(db, envelope([], hour=hour))
        assert (result.outcome, result.open) == ("suspicious_empty", 5)

    assert {missed for _, _, missed in states(db)} == {0}
    warnings = [r for r in caplog.records if r.levelname == "WARNING"]
    assert [r.message for r in warnings] == ["suspicious empty: no postings, so none closed"] * 2

    believed = load_envelope(db, envelope([], hour=25))  # empty for 24 hours: believed

    assert (believed.outcome, believed.missed, believed.closed) == ("loaded", 5, 0)
    closing = load_envelope(db, envelope([], hour=26))
    assert (closing.closed, closing.open) == (5, 0)


def test_postings_coming_back_end_a_suspicious_empty(db: psycopg.Connection) -> None:
    five = [job(n) for n in range(1, 6)]
    load_envelope(db, envelope(five, hour=0))
    load_envelope(db, envelope([], hour=1))  # suspicious from hour 1

    load_envelope(db, envelope(five, hour=2))  # they're back

    assert db.execute("SELECT empty_since FROM core.companies").fetchone() == (None,)
    later = load_envelope(db, envelope([], hour=30))
    assert later.outcome == "suspicious_empty"  # a new empty starts a new 24-hour hold


def test_an_empty_board_with_few_postings_counts_as_misses(db: psycopg.Connection) -> None:
    load_runs(db, [1, 2, 3])

    result = load_envelope(db, envelope([], hour=1))  # fewer than 5 open: not suspicious

    assert (result.outcome, result.missed) == ("loaded", 3)
    load_envelope(db, envelope([], hour=2))
    assert {status for _, status, _ in states(db)} == {"closed"}


# --- simplify: one board (a SimplifyJobs list) that holds many employers ---


def listing(number: int, company: str = "Acme Bank", active: bool = True) -> dict[str, Any]:
    """A SimplifyJobs posting on Workday, with every field the connector checks."""
    return {
        "id": f"s{number}",
        "title": "Data Engineering Intern",
        "url": f"https://acmebank.wd3.myworkdayjobs.com/External/job/Toronto/Intern_R{number}",
        "company_name": company,
        "locations": ["Toronto, ON, Canada"],
        "active": active,
        "is_visible": True,
        "date_posted": 1784073600,
    }


def simplify_envelope(listings: list[dict[str, Any]], *, hour: int = 0) -> dict[str, Any]:
    """A landed file for the SimplifyJobs internships list, fetched `hour` hours after T0."""
    fetched_at = T0 + timedelta(hours=hour)
    return {
        "run_id": new_run_id(fetched_at),
        "company": "SimplifyJobs internships",
        "source": "simplify",
        "token": "Summer2027-Internships",
        "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json",
        "fetched_at": fetched_at.isoformat(),
        "status": "success",
        "http_status": 200,
        "job_count": len(listings),
        "error": None,
        "payload": listings,  # the whole file is the list
    }


def test_simplify_postings_keep_their_own_employer(db: psycopg.Connection) -> None:
    load_envelope(db, simplify_envelope([listing(1, "Acme Bank"), listing(2, "Maple Insurance")]))

    rows = db.execute(
        "SELECT c.name, j.company_name FROM core.jobs AS j JOIN core.companies AS c"
        " USING (company_id) ORDER BY j.job_id"
    ).fetchall()

    assert rows == [
        ("SimplifyJobs internships", "Acme Bank"),
        ("SimplifyJobs internships", "Maple Insurance"),
    ]


def test_loading_the_same_simplify_file_twice_leaves_identical_tables(
    db: psycopg.Connection,
) -> None:
    file = simplify_envelope([listing(1), listing(2)])
    load_envelope(db, file)
    before = snapshot(db)

    result = load_envelope(db, file)

    assert result.outcome == "skipped"
    assert snapshot(db) == before


def test_a_simplify_posting_marked_closed_closes_after_two_runs(db: psycopg.Connection) -> None:
    # SimplifyJobs keeps a closed posting in the file with active false. The connector leaves
    # it out, so to the loader it is simply missing, and the usual two-miss rule applies.
    load_envelope(db, simplify_envelope([listing(1), listing(2)], hour=0))
    load_envelope(db, simplify_envelope([listing(1), listing(2, active=False)], hour=1))

    assert states(db) == [("s1", "open", 0), ("s2", "open", 1)]

    load_envelope(db, simplify_envelope([listing(1), listing(2, active=False)], hour=2))

    assert states(db) == [("s1", "open", 0), ("s2", "closed", 2)]


def test_other_sources_store_no_employer_of_their_own(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1)]))

    assert db.execute("SELECT company_name FROM core.jobs").fetchall() == [(None,)]


def test_a_corrected_employer_is_overwritten(db: psycopg.Connection) -> None:
    load_envelope(db, simplify_envelope([listing(1, "Acme Bnak")], hour=0))
    load_envelope(db, simplify_envelope([listing(1, "Acme Bank")], hour=1))

    assert db.execute("SELECT company_name FROM core.jobs").fetchall() == [("Acme Bank",)]


# What the latest fetch found (migration 0007), for the dashboard's Health page.


# --- workable: the response lists a job once for each place; the connector joins them ---


def workable_envelope(*, hour: int = 0) -> dict[str, Any]:
    """A landed file for Genetec's Workable board (the saved response), fetched `hour` hours
    after T0."""
    fetched_at = T0 + timedelta(hours=hour)
    payload = json.loads((FIXTURES / "workable" / "widget.json").read_text(encoding="utf-8"))
    return {
        "run_id": new_run_id(fetched_at),
        "company": "Genetec",
        "source": "workable",
        "token": "genetec-inc",
        "url": "https://apply.workable.com/api/v1/widget/accounts/genetec-inc?details=true",
        "fetched_at": fetched_at.isoformat(),
        "status": "success",
        "http_status": 200,
        "job_count": 4,  # five entries, four jobs
        "error": None,
        "payload": payload,
    }


def test_a_workable_job_listed_in_two_places_is_one_posting(db: psycopg.Connection) -> None:
    result = load_envelope(db, workable_envelope())

    # Nothing is skipped as a repeated id: the two entries of 7C7D011B1A are one job.
    assert (result.outcome, result.postings, result.skipped_jobs) == ("loaded", 4, 0)
    rows = db.execute(
        "SELECT source_job_id, location, in_gta, remote FROM core.jobs ORDER BY job_id"
    ).fetchall()
    assert rows == [
        ("54A244302B", "Montreal, Quebec, Canada", False, False),
        (
            "7C7D011B1A",
            "Boston, Massachusetts, United States; Hartford, Connecticut, United States",
            False,
            True,
        ),
        ("CB353D4964", "Toronto, Ontario, Canada", True, True),
        ("796B7C5211", "London, England, United Kingdom", False, False),
    ]


def test_loading_the_same_workable_file_twice_leaves_identical_tables(
    db: psycopg.Connection,
) -> None:
    file = workable_envelope()
    load_envelope(db, file)
    before = snapshot(db)

    result = load_envelope(db, file)

    assert result.outcome == "skipped"
    assert snapshot(db) == before


def test_a_second_workable_run_with_the_same_jobs_changes_only_last_seen(
    db: psycopg.Connection,
) -> None:
    # The joining must give the same posting every time, or each run would rewrite the row.
    def fields() -> list[tuple[Any, ...]]:
        return db.execute(
            "SELECT source_job_id, title, location, workplace_type, posted_at, in_canada,"
            " in_ontario, in_gta, remote, status, first_seen_at FROM core.jobs ORDER BY job_id"
        ).fetchall()

    load_envelope(db, workable_envelope(hour=0))
    before = fields()

    result = load_envelope(db, workable_envelope(hour=1))

    assert (result.outcome, result.new, result.open) == ("loaded", 0, 4)
    assert fields() == before
    last_seen = db.execute("SELECT DISTINCT last_seen_at FROM core.jobs").fetchall()
    assert last_seen == [(T0 + timedelta(hours=1),)]


def latest_fetch(db: psycopg.Connection) -> tuple[Any, ...] | None:
    """Return (last_status, last_fetched_at, empty_since) of the only board."""
    query = "SELECT last_status, last_fetched_at, empty_since FROM core.companies"
    return db.execute(query).fetchone()


@pytest.mark.parametrize(
    ("jobs", "status"),
    [([job(1)], "success"), ([], "empty"), ([], "failed"), ([], "not_found")],
)
def test_every_fetch_records_its_status_and_time(
    db: psycopg.Connection, jobs: list[Any], status: str
) -> None:
    load_envelope(db, envelope(jobs, hour=3, status=status))

    assert latest_fetch(db) == (status, T0 + timedelta(hours=3), None)


def test_a_failed_fetch_after_a_good_one_shows_the_failure(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1)], hour=0))

    load_envelope(db, envelope([], hour=1, status="failed"))

    assert latest_fetch(db) == ("failed", T0 + timedelta(hours=1), None)
    assert states(db) == [("1", "open", 0)]  # and still closes nothing


def test_an_older_file_cannot_overwrite_the_latest_status(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([], hour=2, status="failed"))

    load_envelope(db, envelope([job(1)], hour=1))  # older run, arriving late: skipped

    assert latest_fetch(db) == ("failed", T0 + timedelta(hours=2), None)


def test_a_suspicious_empty_records_an_empty_fetch(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(n) for n in range(1, 6)], hour=0))

    load_envelope(db, envelope([], hour=1))

    one_hour_later = T0 + timedelta(hours=1)
    # The fetch itself was empty; empty_since is what makes it suspicious.
    assert latest_fetch(db) == ("empty", one_hour_later, one_hour_later)


def test_a_posting_in_the_gta_is_marked_and_overwritten(db: psycopg.Connection) -> None:
    def in_gta() -> list[tuple[Any, ...]]:
        return db.execute("SELECT source_job_id, in_gta FROM core.jobs ORDER BY job_id").fetchall()

    toronto, ottawa = job(1), {**job(2), "location": {"name": "Ottawa, ON"}}
    load_envelope(db, envelope([toronto, ottawa], hour=0))
    assert in_gta() == [("1", True), ("2", False)]

    moved = {**toronto, "location": {"name": "Ottawa, ON"}}
    load_envelope(db, envelope([moved, ottawa], hour=1))
    assert in_gta() == [("1", False), ("2", False)]


def test_an_internships_term_and_length_are_stored(db: psycopg.Connection) -> None:
    intern = {
        **job(1, "Data Engineering Intern (Summer 2027)"),
        "content": "&lt;p&gt;Join us for an 8-month co-op term.&lt;/p&gt;",  # escaped HTML
    }
    full_time = {**job(2, "Data Engineer"), "content": "&lt;p&gt;A 12-month contract.&lt;/p&gt;"}

    load_envelope(db, envelope([intern, full_time]))

    rows = db.execute(
        "SELECT source_job_id, start_term, duration_months FROM core.jobs ORDER BY job_id"
    ).fetchall()
    assert rows == [("1", "Summer 2027", 8), ("2", None, None)]  # only internships are read


def test_a_pay_range_is_stored_in_whole_units(db: psycopg.Connection) -> None:
    paid = {
        **job(1, "Data Engineering Intern"),
        "pay_input_ranges": [
            {"min_cents": 2400, "max_cents": 2800, "currency_type": "CAD", "title": "Hourly"}
        ],
    }

    load_envelope(db, envelope([paid, job(2)]))

    rows = db.execute(
        "SELECT source_job_id, pay_low, pay_high, pay_currency, pay_period"
        " FROM core.jobs ORDER BY job_id"
    ).fetchall()
    assert rows == [("1", 24, 28, "CAD", "hour"), ("2", None, None, None, None)]


def test_the_database_refuses_half_a_pay_range(db: psycopg.Connection) -> None:
    load_envelope(db, envelope([job(1)]))

    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE core.jobs SET pay_low = 24")  # no high, currency or period


def test_an_internships_skills_are_stored(db: psycopg.Connection) -> None:
    asks = {**job(1, "Data Intern"), "content": "&lt;p&gt;Python and SQL.&lt;/p&gt;"}
    asks_none = {**job(2, "Marketing Intern"), "content": "&lt;p&gt;Love stories.&lt;/p&gt;"}
    full_time = {**job(3, "Data Engineer"), "content": "&lt;p&gt;Python.&lt;/p&gt;"}

    load_envelope(db, envelope([asks, asks_none, full_time]))

    rows = db.execute("SELECT source_job_id, skills FROM core.jobs ORDER BY job_id").fetchall()
    # [] has a description naming no skill; None had no description read (not an internship).
    assert rows == [("1", ["Python", "SQL"]), ("2", []), ("3", None)]
