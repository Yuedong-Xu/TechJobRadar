"""The SQL behind each API endpoint: plain functions that take a connection and return data.

They read only the mart views (sql/migrations/0008-0011), never core.* directly: mart is the
API's interface to the database, so the tables can change without touching this file. Every
query is parameterised (CLAUDE.md conventions). Keeping SQL here and HTTP in app.py means the
queries can be tested without a web server.
"""

from dataclasses import dataclass
from typing import Any, Literal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

PAGE_SIZE = 50  # postings per page of /api/jobs

Level = Literal["intern_coop", "new_grad"]

# The Jobs page's filters. Each one switched on adds its SQL condition, written here: a request
# can only choose which of these fixed conditions apply, never add SQL of its own. The one
# value a person types, the keyword, is sent separately as a query parameter (see jobs()).
FLAG_CONDITIONS: dict[str, str] = {
    "canada": "in_canada",  # in Canada, or remote and open to Canada
    "ontario": "region = 'Ontario'",  # in Canada and names an Ontario place
    "remote": "remote",  # remote anywhere; with canada, remote for Canada
    "new": "is_new",  # new this week (docs/metrics.md)
    "for_me": "for_me",  # matches my alert rules
}
LEVEL_CONDITIONS: dict[str, str] = {
    "intern_coop": "is_intern_coop",
    "new_grad": "is_new_grad",
}

# What the Jobs page shows of each posting, and nothing more (CLAUDE.md rule 6).
JOB_COLUMNS = "job_id, title, company, location, workplace, url, first_seen_at, is_new"


@dataclass(frozen=True)
class JobFilters:
    """The Jobs page's filters: all off, and no keyword, shows every open posting."""

    canada: bool = False
    ontario: bool = False
    remote: bool = False
    new: bool = False
    for_me: bool = False
    level: Level | None = None
    keyword: str | None = None  # found in the title or the employer, in any case


def jobs(conn: psycopg.Connection, filters: JobFilters, page: int = 1) -> dict[str, Any]:
    """Return one page of open postings matching every filter, newest first, and the total.

    Postings are sorted by when they were first seen, newest first. job_id breaks ties, so the
    order is the same on every request and a posting never shows up on two pages. Pages are cut
    with LIMIT and OFFSET: simple, and fast enough for ~40,000 rows.
    """
    conditions = [
        sql.SQL(condition) for name, condition in FLAG_CONDITIONS.items() if getattr(filters, name)
    ]
    params: dict[str, Any] = {"limit": PAGE_SIZE, "offset": (page - 1) * PAGE_SIZE}
    if filters.level:
        conditions.append(sql.SQL(LEVEL_CONDITIONS[filters.level]))
    if filters.keyword:
        conditions.append(sql.SQL("(title ILIKE %(keyword)s OR company ILIKE %(keyword)s)"))
        params["keyword"] = f"%{_escape_like(filters.keyword)}%"
    where = sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("TRUE")

    count_query = sql.SQL("SELECT count(*) FROM mart.open_jobs WHERE {}").format(where)
    page_query = sql.SQL(
        "SELECT {columns} FROM mart.open_jobs WHERE {where}"
        " ORDER BY first_seen_at DESC, posted_at DESC NULLS LAST, job_id DESC"
        " LIMIT %(limit)s OFFSET %(offset)s"
    ).format(columns=sql.SQL(JOB_COLUMNS), where=where)
    count_row = conn.execute(count_query, params).fetchone()
    total = count_row[0] if count_row else 0
    with conn.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(page_query, params).fetchall()
    return {
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
        "pages": -(-total // PAGE_SIZE),  # rounded up: 120 postings are 3 pages
        "jobs": rows,
    }


def _escape_like(text: str) -> str:
    """Make % and _ in a typed keyword match themselves, not "anything" as ILIKE reads them."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Every label mart.board_health can give, problems first: the order the Health page lists them.
HEALTH_ORDER = ("failed", "not_found", "suspicious_empty", "stale", "unknown", "empty", "ok")

# array_position finds a label's place in HEALTH_ORDER, so boards sort problems first, then
# by name. The order is passed as a parameter, so it lives in one place, here.
BOARDS = """
    SELECT board_id, name, source, board_token, last_status, last_fetched_at, empty_since,
           open_postings, health
    FROM mart.board_health
    ORDER BY array_position(%(order)s::text[], health), lower(name), board_id
"""


def health(conn: psycopg.Connection) -> dict[str, Any]:
    """Return every board's health, how many boards have each label, and the newest fetch.

    counts lists every label, zeros included, so the page never has to guess a missing one.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        boards = cursor.execute(BOARDS, {"order": list(HEALTH_ORDER)}).fetchall()
    counts = dict.fromkeys(HEALTH_ORDER, 0)
    for board in boards:
        counts[board["health"]] += 1
    fetched = [board["last_fetched_at"] for board in boards if board["last_fetched_at"]]
    return {"latest_fetch": max(fetched, default=None), "counts": counts, "boards": boards}
