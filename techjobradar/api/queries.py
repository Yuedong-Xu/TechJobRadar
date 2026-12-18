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
    "gta": "in_gta",  # in the Greater Toronto Area (so also Ontario and Canada)
    "remote": "remote",  # remote anywhere; with canada, remote for Canada
    "new": "is_new",  # new this week (docs/metrics.md)
    "for_me": "for_me",  # matches my alert rules
}
# The public site (TJR_PUBLIC, app.py) doesn't list SimplifyJobs postings: the lists have no
# licence, and TechJobRadar uses them for my own search and never republishes them (PLAN.md,
# "Workday through SimplifyJobs"). They still count in the Market numbers, which are totals,
# not a copy of the list.
PUBLIC_CONDITION = "source <> 'simplify'"

LEVEL_CONDITIONS: dict[str, str] = {
    "intern_coop": "is_intern_coop",
    "new_grad": "is_new_grad",
}

# What the Jobs page shows of each posting, and nothing more (CLAUDE.md rule 6).
JOB_COLUMNS = (
    "job_id, title, company, location, workplace, url, first_seen_at, is_new,"
    " start_term, duration_months"
)


@dataclass(frozen=True)
class JobFilters:
    """The Jobs page's filters: all off, and no keyword, shows every open posting."""

    canada: bool = False
    ontario: bool = False
    gta: bool = False
    remote: bool = False
    new: bool = False
    for_me: bool = False
    level: Level | None = None
    keyword: str | None = None  # found in the title or the employer, in any case
    public: bool = False  # the public site: leave out postings it may not list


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
    if filters.public:
        conditions.append(sql.SQL(PUBLIC_CONDITION))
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


# The Market page. "Who is hiring most?" can rank employers two ways; like the Jobs filters,
# the request picks one of these fixed ORDER BY clauses and never writes SQL itself.
TOP_COMPANIES = 20
CompanyRanking = Literal["open", "in_canada"]
COMPANY_ORDER: dict[str, str] = {
    "open": "open_postings DESC, open_in_canada DESC, company",
    "in_canada": "open_in_canada DESC, open_postings DESC, company",
}

SUMMARY = """
    SELECT open_postings, new_this_week, for_me, for_me_new_this_week, data_as_of
    FROM mart.market_summary
"""
REGIONS = "SELECT region, open_postings, share FROM mart.open_by_region ORDER BY sort_order"
WORKPLACES = (
    "SELECT workplace, open_postings, share FROM mart.open_by_workplace ORDER BY sort_order"
)


def market(conn: psycopg.Connection, rank_companies_by: CompanyRanking = "open") -> dict[str, Any]:
    """Return the Market page: the headline numbers, the top employers, regions and workplaces.

    Every number comes straight from a mart view (docs/metrics.md); nothing is computed here,
    so the API and a hand-written query over the same views can't disagree.
    """
    companies = sql.SQL(
        "SELECT company, open_postings, open_in_canada FROM mart.open_by_company"
        " ORDER BY {order} LIMIT %(limit)s"
    ).format(order=sql.SQL(COMPANY_ORDER[rank_companies_by]))
    with conn.cursor(row_factory=dict_row) as cursor:
        summary = cursor.execute(SUMMARY).fetchone() or {}
        top = cursor.execute(companies, {"limit": TOP_COMPANIES}).fetchall()
        regions = cursor.execute(REGIONS).fetchall()
        workplaces = cursor.execute(WORKPLACES).fetchall()
    return {**summary, "top_companies": top, "regions": regions, "workplaces": workplaces}


# The intern market (mart.intern_*, migration 0014). The request names an area by its key; the
# views name it by its label.
AREAS: dict[str, str] = {"gta": "GTA", "ontario": "Ontario", "canada": "Canada"}
AreaKey = Literal["gta", "ontario", "canada"]
TOP_INTERN_EMPLOYERS = 15

INTERN_QUERIES: dict[str, str] = {
    "summary": """
        SELECT open_postings, new_this_week, with_start_term, with_duration, with_cad_pay,
               with_description
        FROM mart.intern_summary WHERE area = %(area)s
    """,
    "pay": """
        SELECT postings, median_hourly_cad, p25_hourly_cad, p75_hourly_cad
        FROM mart.intern_pay WHERE area = %(area)s
    """,
    "roles": """
        SELECT role, open_postings, share FROM mart.intern_by_role
        WHERE area = %(area)s ORDER BY sort_order
    """,
    "terms": """
        SELECT term, open_postings, share FROM mart.intern_by_term
        WHERE area = %(area)s ORDER BY sort_order
    """,
    "durations": """
        SELECT duration, open_postings, share FROM mart.intern_by_duration
        WHERE area = %(area)s ORDER BY sort_order
    """,
    "employers": """
        SELECT company, open_postings FROM mart.intern_employers
        WHERE area = %(area)s ORDER BY open_postings DESC, company LIMIT %(employers)s
    """,
    "skills": """
        SELECT skill, category, postings, described_postings, share FROM mart.intern_skills
        WHERE area = %(area)s ORDER BY postings DESC, skill
    """,
    "skill_categories": """
        SELECT category, postings, described_postings, share FROM mart.intern_skill_categories
        WHERE area = %(area)s ORDER BY category_order
    """,
}


def interns(conn: psycopg.Connection, area: AreaKey) -> dict[str, Any]:
    """Return the intern market of one area: every number straight from the mart views."""
    params = {"area": AREAS[area], "employers": TOP_INTERN_EMPLOYERS}
    with conn.cursor(row_factory=dict_row) as cursor:
        summary = cursor.execute(INTERN_QUERIES["summary"], params).fetchone() or {}
        pay = cursor.execute(INTERN_QUERIES["pay"], params).fetchone() or {}
        lists = {
            name: cursor.execute(INTERN_QUERIES[name], params).fetchall()
            for name in ("roles", "terms", "durations", "employers", "skills", "skill_categories")
        }
    return {"area": AREAS[area], **summary, "pay": pay, **lists}
