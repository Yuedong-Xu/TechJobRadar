"""The dashboard's API: read-only JSON for the Jobs, Market and Health pages (PLAN.md Step 8).

Run it locally with `make api`; FastAPI writes the API's documentation itself, at
http://localhost:8000/docs. Each endpoint opens its own read-only connection (get_conn), calls
one function in queries.py, and returns its result in a pydantic model. The models are the
API's contract: FastAPI checks every response against them and publishes them in /docs.

Only what the dashboard shows leaves the database: never a description (CLAUDE.md rule 6).

The public site runs with TJR_PUBLIC=1 (decided 2026-12-17). It then lists no SimplifyJobs
posting (their lists have no licence) and hides everything about my alert rules ("for me"),
which would show what I'm looking for. The API leaves these out itself, so hiding a button
in the page isn't what protects them. Locally TJR_PUBLIC is unset and everything shows.
"""

import os
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel

from techjobradar.api import queries
from techjobradar.db.connection import connect

app = FastAPI(
    title="TechJobRadar API",
    description="Read-only JSON for the TechJobRadar dashboard, from the mart views.",
    version="1.0",
)


def get_conn() -> Iterator[psycopg.Connection]:
    """Give one request a read-only connection, closed when the request ends.

    FastAPI calls this for every endpoint that asks for a Conn (dependency injection), and runs
    the code after `yield` once the response is ready. Tests can swap it out the same way.
    """
    with connect(autocommit=True, read_only=True) as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


def is_public() -> bool:
    """True on the public site: TJR_PUBLIC is set to 1 or true. Read on every request."""
    return os.environ.get("TJR_PUBLIC", "").strip().lower() in ("1", "true")


class Config(BaseModel):
    """What the page needs to know about this site before it shows anything."""

    public: bool  # True: no "for me" anywhere, and SimplifyJobs postings aren't listed


@app.get("/api/config")
def get_config() -> Config:
    """Whether this is the public site, so the page can leave out what the API won't serve."""
    return Config(public=is_public())


class Board(BaseModel):
    """One tracked job board and what its latest fetch found (mart.board_health)."""

    board_id: int
    name: str
    source: str
    board_token: str
    last_status: str | None
    last_fetched_at: datetime | None
    empty_since: datetime | None
    open_postings: int
    health: str


class Health(BaseModel):
    """The Health page: every board, problems first, and how many boards have each label."""

    latest_fetch: datetime | None
    counts: dict[str, int]
    boards: list[Board]


class Job(BaseModel):
    """One open posting as the Jobs page shows it: no description (CLAUDE.md rule 6)."""

    job_id: int
    title: str
    company: str
    location: str | None
    workplace: str
    url: str | None
    first_seen_at: datetime
    is_new: bool
    start_term: str | None  # an internship's start, "Summer 2027"; None: not stated
    duration_months: int | None  # an internship's length; None: not stated


class JobPage(BaseModel):
    """One page of open postings, and how many match in all."""

    total: int
    page: int
    page_size: int
    pages: int
    jobs: list[Job]


@app.get("/api/jobs")
def get_jobs(
    conn: Conn,
    canada: bool = False,
    ontario: bool = False,
    gta: bool = False,
    remote: bool = False,
    new: bool = False,
    for_me: bool = False,
    level: queries.Level | None = None,
    q: Annotated[str | None, Query(max_length=100, description="Keyword")] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
) -> JobPage:
    """Open postings matching every filter switched on, newest first, 50 per page.

    level must be intern_coop or new_grad; FastAPI answers 422 for anything else, before any
    SQL runs. q is a keyword found in the title or the employer, in any case. On the public
    site, SimplifyJobs postings aren't listed and for_me is refused (403).
    """
    public = is_public()
    if public and for_me:
        raise HTTPException(status_code=403, detail="for_me isn't available on the public site")
    filters = queries.JobFilters(
        canada=canada,
        ontario=ontario,
        gta=gta,
        remote=remote,
        new=new,
        for_me=for_me,
        level=level,
        keyword=(q or "").strip() or None,
        public=public,
    )
    return JobPage(**queries.jobs(conn, filters, page))


class CompanyCount(BaseModel):
    """One employer's open postings (mart.open_by_company)."""

    company: str
    open_postings: int
    open_in_canada: int


class RegionShare(BaseModel):
    """One region's open postings and share (mart.open_by_region)."""

    region: str
    open_postings: int
    share: float | None  # 0 to 1; None: fewer than 10 open postings, "not enough data"


class WorkplaceShare(BaseModel):
    """One workplace type's open postings and share (mart.open_by_workplace)."""

    workplace: str
    open_postings: int
    share: float | None  # 0 to 1; None: fewer than 10 open postings, "not enough data"


class Market(BaseModel):
    """The Market page's numbers (docs/metrics.md)."""

    open_postings: int
    new_this_week: int
    for_me: int | None  # None on the public site
    for_me_new_this_week: int | None  # None on the public site
    data_as_of: datetime | None
    top_companies: list[CompanyCount]
    regions: list[RegionShare]
    workplaces: list[WorkplaceShare]


@app.get("/api/market")
def get_market(conn: Conn, rank_companies_by: queries.CompanyRanking = "open") -> Market:
    """The headline counts, the top 20 employers (by all open postings, or by those in
    Canada), and open postings per region and per workplace type with their shares."""
    market = queries.market(conn, rank_companies_by)
    if is_public():
        market.update(for_me=None, for_me_new_this_week=None)
    return Market(**market)


class Share(BaseModel):
    """One category of an intern breakdown: its open postings and share of the area's."""

    open_postings: int
    share: float | None  # 0 to 1; None: fewer than 10 postings in the area


class RoleShare(Share):
    role: str


class TermShare(Share):
    term: str  # "Summer 2027", or "Not stated"


class DurationShare(Share):
    duration: str  # "4 months" ... "16 months", or "Not stated"


class InternEmployer(BaseModel):
    company: str
    open_postings: int


class SkillShare(BaseModel):
    """How many postings with a description name a skill, and what share of them that is."""

    skill: str
    category: str  # Languages, Frontend, Backend & APIs, Cloud... (mart.skill_categories)
    postings: int
    described_postings: int
    share: float | None  # None: fewer than 10 postings with a description


class SkillCategoryShare(BaseModel):
    """How many postings with a description name at least one skill of a category."""

    category: str
    postings: int
    described_postings: int
    share: float | None  # None: fewer than 10 postings with a description


class InternPay(BaseModel):
    """Hourly pay in CAD from the postings with a CAD range; None under 10 of them."""

    postings: int
    median_hourly_cad: float | None
    p25_hourly_cad: float | None
    p75_hourly_cad: float | None


class Interns(BaseModel):
    """The intern and co-op market of one area (docs/metrics.md)."""

    area: str  # GTA, Ontario or Canada
    open_postings: int
    new_this_week: int
    with_start_term: int
    with_duration: int
    with_cad_pay: int
    with_description: int
    pay: InternPay
    roles: list[RoleShare]
    terms: list[TermShare]
    durations: list[DurationShare]
    employers: list[InternEmployer]
    skills: list[SkillShare]  # every skill named at least once, most asked first
    skill_categories: list[SkillCategoryShare]  # all 12 categories, in order


@app.get("/api/interns")
def get_interns(conn: Conn, area: queries.AreaKey = "gta") -> Interns:
    """Open intern and co-op postings in the GTA, Ontario or Canada: roles, start terms,
    lengths, top 15 employers, hourly pay, and every skill asked for, with its category.

    Every number is a total, so the public site shows it all; SimplifyJobs postings count but
    aren't listed."""
    return Interns(**queries.interns(conn, area))


@app.get("/api/health")
def get_health(conn: Conn) -> Health:
    """Every board's latest fetch, labelled ok, empty, suspicious_empty, not_found, failed,
    stale or unknown (docs/metrics.md, migration 0011)."""
    return Health(**queries.health(conn))
