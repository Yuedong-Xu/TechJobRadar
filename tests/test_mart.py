"""Prove the mart views count what docs/metrics.md says they count.

Each test writes rows straight into core.companies and core.jobs (the loader has its own tests
in test_load.py), so every edge case can be set up exactly, then reads the views.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import psycopg
import pytest

from techjobradar.normalize.skills import CATEGORIES

T0 = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def add_board(db: psycopg.Connection, name: str = "Acme", source: str = "greenhouse") -> int:
    """Add a job board and return its company_id."""
    row = db.execute(
        "INSERT INTO core.companies (source, board_token, name) VALUES (%s, %s, %s)"
        " RETURNING company_id",
        (source, name.lower().replace(" ", "-"), name),
    ).fetchone()
    assert row is not None
    return row[0]


def add_job(db: psycopg.Connection, company_id: int, number: int, **fields: Any) -> int:
    """Add a posting with sensible defaults (open, Toronto-like facts off) and return its job_id.

    Any core.jobs column can be passed to override a default. A closed posting gets closed_at,
    which the table's check requires.
    """
    row = {
        "company_id": company_id,
        "source_job_id": str(number),
        "title": "Data Engineer",
        "status": "open",
        "first_seen_at": T0,
        "last_seen_at": T0,
        "in_canada": False,
        "in_ontario": False,
        "remote": False,
        **fields,
    }
    if row["status"] == "closed":
        row.setdefault("closed_at", T0)
    columns = ", ".join(row)
    values = ", ".join(f"%({column})s" for column in row)
    inserted = db.execute(
        f"INSERT INTO core.jobs ({columns}) VALUES ({values}) RETURNING job_id", row
    ).fetchone()
    assert inserted is not None
    return inserted[0]


def open_jobs(db: psycopg.Connection, *columns: str) -> list[tuple[Any, ...]]:
    """Return the given columns of mart.open_jobs, in job_id order."""
    return db.execute(f"SELECT {', '.join(columns)} FROM mart.open_jobs ORDER BY job_id").fetchall()


# mart.open_jobs: which postings, and the employer.


def test_only_open_postings_are_listed(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_job(db, acme, 1)
    add_job(db, acme, 2, status="closed")

    assert open_jobs(db, "title", "company", "source") == [("Data Engineer", "Acme", "greenhouse")]


def test_a_list_board_shows_each_postings_own_employer(db: psycopg.Connection) -> None:
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_job(db, simplify, 1, company_name="TD Bank")
    add_job(db, simplify, 2, company_name="RBC")

    assert open_jobs(db, "company") == [("TD Bank",), ("RBC",)]


# mart.open_jobs: workplace.


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("remote", "remote"),
        ("hybrid", "hybrid"),
        ("onsite", "onsite"),
        (None, "not stated"),  # Greenhouse and simplify never say
        ("unspecified", "not stated"),  # Lever, now and then
    ],
)
def test_workplace_is_one_of_four_values(
    db: psycopg.Connection, stored: str | None, shown: str
) -> None:
    add_job(db, add_board(db), 1, workplace_type=stored)

    assert open_jobs(db, "workplace") == [(shown,)]


# mart.open_jobs: region.


@pytest.mark.parametrize(
    ("in_canada", "in_ontario", "remote", "region"),
    [
        (True, True, False, "Ontario"),
        (True, True, True, "Ontario"),  # "Toronto or remote": Ontario comes first
        (True, False, False, "Rest of Canada"),
        (True, False, True, "Remote for Canada"),
        (False, False, False, "Outside Canada"),
        (False, False, True, "Outside Canada"),  # remote, but not open to Canada
        (False, True, False, "Outside Canada"),  # "Richmond Hill Rd, Staten Island, NY"
        (None, None, None, "Unknown"),  # not loaded since migration 0003
    ],
)
def test_each_posting_falls_in_exactly_one_region(
    db: psycopg.Connection,
    in_canada: bool | None,
    in_ontario: bool | None,
    remote: bool | None,
    region: str,
) -> None:
    add_job(db, add_board(db), 1, in_canada=in_canada, in_ontario=in_ontario, remote=remote)

    assert open_jobs(db, "region") == [(region,)]


def test_the_regions_add_up_to_every_open_posting(db: psycopg.Connection) -> None:
    acme = add_board(db)
    facts = [
        (True, True, False),
        (True, False, False),
        (True, False, True),
        (False, False, False),
        (False, True, True),
        (None, None, None),
    ]
    for number, (in_canada, in_ontario, remote) in enumerate(facts, start=1):
        add_job(db, acme, number, in_canada=in_canada, in_ontario=in_ontario, remote=remote)
    add_job(db, acme, 99, status="closed")

    by_region = db.execute("SELECT region, count(*) FROM mart.open_jobs GROUP BY region").fetchall()
    open_total = db.execute("SELECT count(*) FROM core.jobs WHERE status = 'open'").fetchone()

    assert sum(count for _, count in by_region) == open_total[0] == 6  # none dropped or doubled
    assert len(by_region) == 5


# mart.open_jobs: level, read from the title.


@pytest.mark.parametrize(
    ("title", "intern_coop", "new_grad"),
    [
        ("Data Engineering Intern", True, False),
        ("SOFTWARE INTERN", True, False),  # any case
        ("Software Engineer Co-op - Summer 2027", True, False),
        ("Intern/Co-op - Site Engineering", True, False),  # punctuation is a word boundary
        ("Summer Student - Risk Analytics", True, False),
        ("Stagiaire en génie logiciel", True, False),
        ("Internal Tools Engineer", False, False),  # "intern" inside a word
        ("International Sales Manager", False, False),
        ("Stage Crew Chief", False, False),  # "stage" is left out on purpose
        ("Placement Specialist", False, False),
        ("Software Engineer, New Grad", False, True),
        ("Research Scientist - PhD New College Grad", False, True),
        ("Graduate Software Engineer", False, True),
        ("Entry-Level Data Analyst", False, True),
        ("Jr. Developer", False, True),
        ("Undergraduate Research Assistant Intern", True, False),  # not "graduate"
        ("Campus Security Officer", False, False),
        ("Senior Data Engineer", False, False),
    ],
)
def test_the_level_is_read_from_whole_words_in_the_title(
    db: psycopg.Connection, title: str, intern_coop: bool, new_grad: bool
) -> None:
    add_job(db, add_board(db), 1, title=title)

    assert open_jobs(db, "is_intern_coop", "is_new_grad") == [(intern_coop, new_grad)]


# mart.open_jobs: new this week, and for me.


def days_ago(days: float) -> datetime:
    """A time `days` days before now: "new" is relative to the clock, unlike the loader's times."""
    return datetime.now(UTC) - timedelta(days=days)


def test_a_boards_first_load_is_not_new(db: psycopg.Connection) -> None:
    added_yesterday = add_board(db)
    first_load = days_ago(1)  # one fetch time for the whole load, as the loader stores it
    add_job(db, added_yesterday, 1, first_seen_at=first_load)
    add_job(db, added_yesterday, 2, first_seen_at=first_load)

    assert open_jobs(db, "is_new") == [(False,), (False,)]  # its backlog, not new postings


def test_a_posting_that_appears_after_the_first_load_is_new_for_seven_days(
    db: psycopg.Connection,
) -> None:
    acme = add_board(db)
    add_job(db, acme, 1, first_seen_at=days_ago(30))  # the board's first load
    add_job(db, acme, 2, first_seen_at=days_ago(8))  # appeared later, but over a week ago
    add_job(db, acme, 3, first_seen_at=days_ago(2))

    assert open_jobs(db, "is_new") == [(False,), (False,), (True,)]


def test_the_first_load_counts_even_if_its_postings_closed(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_job(db, acme, 1, first_seen_at=days_ago(30), status="closed")
    add_job(db, acme, 2, first_seen_at=days_ago(2))

    assert open_jobs(db, "job_id", "is_new") == [(2, True)]


def test_each_board_has_its_own_first_load(db: psycopg.Connection) -> None:
    old_board, new_board = add_board(db, "Old"), add_board(db, "New")
    add_job(db, old_board, 1, first_seen_at=days_ago(30))
    add_job(db, old_board, 2, first_seen_at=days_ago(2))
    add_job(db, new_board, 3, first_seen_at=days_ago(2))  # same day, but new_board's backlog

    assert open_jobs(db, "company", "is_new") == [("Old", False), ("Old", True), ("New", False)]


def test_a_posting_alerted_on_telegram_is_for_me(db: psycopg.Connection) -> None:
    acme = add_board(db)
    alerted = add_job(db, acme, 1)
    add_job(db, acme, 2)
    db.execute(
        "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, 'telegram', %s)",
        (alerted, T0),
    )

    assert open_jobs(db, "job_id", "for_me") == [(alerted, True), (alerted + 1, False)]


# Market views: the headline numbers and the employers.


def add_small_market(db: psycopg.Connection) -> None:
    """Add a small, known market: 4 open postings, 1 new this week, 1 alerted.

    Acme (greenhouse) was first loaded 30 days ago; a list board (simplify) yesterday, so its
    postings are its backlog, not new.
    """
    acme = add_board(db)
    add_job(db, acme, 1, first_seen_at=days_ago(30), in_canada=True)
    alerted = add_job(db, acme, 2, first_seen_at=days_ago(2), in_canada=True, in_ontario=True)
    add_job(db, acme, 3, first_seen_at=days_ago(30), status="closed")
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    yesterday = days_ago(1)
    add_job(db, simplify, 1, company_name="TD Bank", first_seen_at=yesterday, in_canada=True)
    add_job(db, simplify, 2, company_name="RBC", first_seen_at=yesterday)
    db.execute(
        "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, 'telegram', %s)",
        (alerted, T0),
    )


def summary(db: psycopg.Connection) -> tuple[Any, ...] | None:
    """Return the four counts of mart.market_summary."""
    columns = "open_postings, new_this_week, for_me, for_me_new_this_week"
    return db.execute(f"SELECT {columns} FROM mart.market_summary").fetchone()


def test_the_summary_counts_a_known_market(db: psycopg.Connection) -> None:
    add_small_market(db)

    assert summary(db) == (4, 1, 1, 1)


def test_the_summary_matches_a_hand_written_query_on_core(db: psycopg.Connection) -> None:
    add_small_market(db)
    # Written straight against core.*, without the views: the check PLAN.md's Step 8 asks for.
    hand_written = db.execute(
        """
        SELECT count(*),
               count(*) FILTER (WHERE EXISTS (
                   SELECT 1 FROM ops.alerts_sent a
                   WHERE a.job_id = j.job_id AND a.channel = 'telegram'))
        FROM core.jobs j WHERE j.status = 'open'
        """
    ).fetchone()

    view = db.execute("SELECT open_postings, for_me FROM mart.market_summary").fetchone()
    assert view == hand_written


def test_an_empty_database_gives_zeros_not_no_row(db: psycopg.Connection) -> None:
    assert summary(db) == (0, 0, 0, 0)
    assert db.execute("SELECT data_as_of FROM mart.market_summary").fetchone() == (None,)


def test_data_as_of_is_the_latest_fetch_that_saw_a_posting(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_job(db, acme, 1, last_seen_at=T0)
    add_job(db, acme, 2, last_seen_at=T0 + timedelta(hours=1))

    as_of = db.execute("SELECT data_as_of FROM mart.market_summary").fetchone()
    assert as_of == (T0 + timedelta(hours=1),)


def test_open_postings_are_counted_per_employer(db: psycopg.Connection) -> None:
    add_small_market(db)

    rows = db.execute(
        "SELECT company, open_postings, open_in_canada FROM mart.open_by_company ORDER BY company"
    ).fetchall()

    # The list board counts under each posting's own employer, never under its own name.
    assert rows == [("Acme", 2, 2), ("RBC", 1, 0), ("TD Bank", 1, 1)]
    assert sum(open_postings for _, open_postings, _ in rows) == 4  # every open posting, once


# Share views: regions and workplace types.


def by_region(db: psycopg.Connection) -> list[tuple[Any, ...]]:
    """Return (region, open_postings, share) in the page's order."""
    query = "SELECT region, open_postings, share FROM mart.open_by_region ORDER BY sort_order"
    return db.execute(query).fetchall()


def add_postings(
    db: psycopg.Connection, company_id: int, count: int, start: int, **fields: Any
) -> None:
    """Add `count` open postings with the same fields, numbered from `start`."""
    for number in range(start, start + count):
        add_job(db, company_id, number, **fields)


def test_a_share_is_the_groups_postings_over_all_postings(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_postings(db, acme, 4, 1, in_canada=True, in_ontario=True)
    add_postings(db, acme, 6, 5)  # outside Canada

    assert by_region(db) == [
        ("Ontario", 4, Decimal("0.4")),
        ("Rest of Canada", 0, Decimal("0")),  # every region is listed, zeros included
        ("Remote for Canada", 0, Decimal("0")),
        ("Outside Canada", 6, Decimal("0.6")),
        ("Unknown", 0, Decimal("0")),
    ]


def test_shares_need_ten_postings_but_counts_are_always_shown(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_postings(db, acme, 3, 1, in_canada=True, in_ontario=True)
    add_postings(db, acme, 6, 4)  # 9 in all: one short

    rows = by_region(db)

    assert [(region, count) for region, count, _ in rows][:1] == [("Ontario", 3)]
    assert {share for _, _, share in rows} == {None}  # "not enough data"


def test_the_shares_add_up_to_one_and_the_counts_to_every_posting(
    db: psycopg.Connection,
) -> None:
    acme = add_board(db)
    add_postings(db, acme, 7, 1, in_canada=True, in_ontario=True)
    add_postings(db, acme, 5, 8, in_canada=True, remote=True)
    add_postings(db, acme, 11, 13)
    add_postings(db, acme, 2, 24, in_canada=None, in_ontario=None, remote=None)

    rows = by_region(db)

    assert sum(count for _, count, _ in rows) == 25
    assert round(sum(share for _, _, share in rows), 12) == 1  # 7/25 + 5/25 + 11/25 + 2/25


def test_every_category_the_base_view_produces_is_listed(db: psycopg.Connection) -> None:
    # A region or workplace missing from the VALUES lists would drop its postings silently.
    acme = add_board(db)
    facts = [(True, True, False), (True, False, False), (True, False, True), (False,) * 3]
    for number, (in_canada, in_ontario, remote) in enumerate(facts, start=1):
        add_job(db, acme, number, in_canada=in_canada, in_ontario=in_ontario, remote=remote)
    add_job(db, acme, 5, in_canada=None, in_ontario=None, remote=None)
    for number, workplace in enumerate(["remote", "hybrid", "onsite", None], start=6):
        add_job(db, acme, number, workplace_type=workplace)

    for view, column in [("open_by_region", "region"), ("open_by_workplace", "workplace")]:
        produced = db.execute(f"SELECT DISTINCT {column} FROM mart.open_jobs").fetchall()
        listed = db.execute(f"SELECT {column} FROM mart.{view}").fetchall()
        assert set(produced) <= set(listed)


def test_postings_are_counted_per_workplace_type(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_postings(db, acme, 5, 1, workplace_type="remote")
    add_postings(db, acme, 3, 6, workplace_type="unspecified")  # Lever's: not stated
    add_postings(db, acme, 2, 9)

    rows = db.execute(
        "SELECT workplace, open_postings, share FROM mart.open_by_workplace ORDER BY sort_order"
    ).fetchall()

    assert rows == [
        ("remote", 5, Decimal("0.5")),
        ("hybrid", 0, Decimal("0")),
        ("onsite", 0, Decimal("0")),
        ("not stated", 5, Decimal("0.5")),
    ]


# Health view: one label per board.


def set_fetch(
    db: psycopg.Connection,
    company_id: int,
    status: str | None,
    hours: float = 0,
    empty_since: datetime | None = None,
) -> None:
    """Store a board's latest fetch as the loader would: its status, `hours` after T0."""
    db.execute(
        "UPDATE core.companies SET last_status = %s, last_fetched_at = %s, empty_since = %s"
        " WHERE company_id = %s",
        (status, None if status is None else T0 + timedelta(hours=hours), empty_since, company_id),
    )


def health(db: psycopg.Connection) -> dict[str, str]:
    """Return {board name: health}."""
    return dict(db.execute("SELECT name, health FROM mart.board_health").fetchall())


@pytest.mark.parametrize(
    ("status", "health_label"),
    [("success", "ok"), ("empty", "empty"), ("failed", "failed"), ("not_found", "not_found")],
)
def test_the_latest_fetch_decides_a_boards_health(
    db: psycopg.Connection, status: str, health_label: str
) -> None:
    set_fetch(db, add_board(db), status)

    assert health(db) == {"Acme": health_label}


def test_a_board_not_loaded_since_the_status_was_added_is_unknown(db: psycopg.Connection) -> None:
    add_board(db)  # last_status NULL

    assert health(db) == {"Acme": "unknown"}


def test_an_empty_board_is_suspicious_for_24_hours_then_believed(db: psycopg.Connection) -> None:
    acme = add_board(db)
    empty_since = T0

    set_fetch(db, acme, "empty", hours=23, empty_since=empty_since)
    assert health(db) == {"Acme": "suspicious_empty"}

    set_fetch(db, acme, "empty", hours=24, empty_since=empty_since)  # the loader keeps it set
    assert health(db) == {"Acme": "empty"}


def test_a_board_left_out_of_the_latest_runs_is_stale(db: psycopg.Connection) -> None:
    fresh, gone, late = add_board(db, "Fresh"), add_board(db, "Gone"), add_board(db, "Late")
    set_fetch(db, fresh, "success", hours=10)
    set_fetch(db, gone, "success", hours=7)  # 3 hours behind the newest fetch
    set_fetch(db, late, "success", hours=9.5)  # a fetch late in the same run: fine

    assert health(db) == {"Fresh": "ok", "Gone": "stale", "Late": "ok"}


def test_stale_wins_over_an_old_failure(db: psycopg.Connection) -> None:
    fresh, gone = add_board(db, "Fresh"), add_board(db, "Gone")
    set_fetch(db, fresh, "success", hours=10)
    set_fetch(db, gone, "failed", hours=1)  # failed long ago, and no fetch since

    assert health(db)["Gone"] == "stale"


def test_a_failed_fetch_wins_over_an_earlier_suspicious_empty(db: psycopg.Connection) -> None:
    # A failed fetch leaves empty_since as it was; the latest fact is the failure.
    set_fetch(db, add_board(db), "failed", hours=2, empty_since=T0)

    assert health(db) == {"Acme": "failed"}


def test_each_board_shows_its_open_postings(db: psycopg.Connection) -> None:
    acme = add_board(db, "Acme")
    add_board(db, "Quiet")
    add_job(db, acme, 1)
    add_job(db, acme, 2)
    add_job(db, acme, 3, status="closed")

    rows = db.execute("SELECT name, open_postings FROM mart.board_health ORDER BY name").fetchall()
    assert rows == [("Acme", 2), ("Quiet", 0)]  # a board with no postings is still listed


# Conventions.


def test_every_mart_column_is_described(db: psycopg.Connection) -> None:
    undescribed = db.execute(
        """
        SELECT r.relname, a.attname
        FROM pg_catalog.pg_attribute AS a
        JOIN pg_catalog.pg_class AS r ON r.oid = a.attrelid
        JOIN pg_catalog.pg_namespace AS n ON n.oid = r.relnamespace
        WHERE n.nspname = 'mart' AND a.attnum > 0 AND NOT a.attisdropped
          AND col_description(a.attrelid, a.attnum) IS NULL
        """
    ).fetchall()

    assert undescribed == []  # CLAUDE.md: every column described


# mart.open_jobs: role, from the title (migration 0013).


@pytest.mark.parametrize(
    ("title", "role"),
    [
        ("Junior Software Developer Co-op Intern", "Software (general)"),
        ("Full Stack Software Engineer Intern", "Full stack"),
        ("Software Engineer Intern, Fullstack", "Full stack"),
        ("Backend Software Engineer Intern", "Backend"),
        ("Front-End Developer Intern", "Frontend"),
        ("iOS Engineering Intern", "Mobile"),
        (
            "Data Engineering Intern - AI & Analytics",
            "Data engineering",
        ),  # before ML and "engineer"
        ("Data Scientist Intern Co-op", "Data science"),
        ("Machine Learning Software Engineer Co-op", "Machine learning & AI"),
        ("Quantitative Equity Developer Intern", "Quant"),
        ("Quantum and Chemistry Research Intern", "Business & other"),  # quantum isn't quant
        ("Data Analyst Co-op Intern", "Data & business analysis"),
        ("Analog/Mixed-Signal IC Design Co-Op/Intern", "Hardware & engineering"),  # not Design
        ("Physical Design Engineer Intern", "Hardware & engineering"),
        ("Stage automatisation industrielle | PLC et robot", "Hardware & engineering"),
        ("Cloud Engineer Intern", "IT, cloud & security"),
        ("May 2027 Desktop Support Co-op", "IT, cloud & security"),
        ("Associate Product Manager Intern", "Product management"),
        ("Graphic Design Intern", "Design"),
        ("Intern - Sales Support", "Business & other"),
    ],
)
def test_the_role_is_read_from_the_title(db: psycopg.Connection, title: str, role: str) -> None:
    add_job(db, add_board(db), 1, title=title)

    assert open_jobs(db, "role") == [(role,)]


@pytest.mark.parametrize(
    ("category", "role"),
    [("Software", "Software (general)"), ("Quant", "Quant"),
     ("Hardware", "Hardware & engineering"), ("Product", "Product management"),
     ("AI/ML/Data", "Business & other")],  # its titles without a data word weren't data roles
)  # fmt: skip
def test_a_simplify_title_without_a_role_uses_its_category(
    db: psycopg.Connection, category: str, role: str
) -> None:
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_job(db, simplify, 1, title="Summer 2027 Intern", department=category, company_name="TD")

    assert open_jobs(db, "role") == [(role,)]


def test_the_title_wins_over_simplifys_category(db: psycopg.Connection) -> None:
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_job(db, simplify, 1, title="Data Analyst Intern", department="Software", company_name="TD")

    assert open_jobs(db, "role") == [("Data & business analysis",)]


# Intern views: GTA within Ontario within Canada (migration 0014).

PLACES = {  # (in_canada, in_ontario, in_gta) of a posting in each place
    "toronto": (True, True, True),
    "ottawa": (True, True, False),
    "vancouver": (True, False, False),
    "seattle": (False, False, False),
}


def add_intern(
    db: psycopg.Connection, company_id: int, number: int, place: str, **fields: Any
) -> int:
    """Add an open internship in one of PLACES; any core.jobs column can be overridden."""
    in_canada, in_ontario, in_gta = PLACES[place]
    fields.setdefault("title", "Software Engineer Intern")
    return add_job(db, company_id, number, in_canada=in_canada, in_ontario=in_ontario,
                   in_gta=in_gta, **fields)  # fmt: skip


def by_area(db: psycopg.Connection, query: str) -> dict[str, Any]:
    """Run a query returning (area, value) rows; return {area: value}."""
    return dict(db.execute(query).fetchall())


def test_the_areas_nest_and_only_open_internships_in_canada_count(db: psycopg.Connection) -> None:
    acme = add_board(db)
    for number, place in enumerate(["toronto", "ottawa", "vancouver", "seattle"], start=1):
        add_intern(db, acme, number, place)
    add_intern(db, acme, 5, "toronto", title="Software Engineer")  # not an internship
    add_intern(db, acme, 6, "toronto", status="closed")

    counts = by_area(db, "SELECT area, open_postings FROM mart.intern_summary")

    assert counts == {"GTA": 1, "Ontario": 2, "Canada": 3}


def test_every_role_is_listed_in_every_area(db: psycopg.Connection) -> None:
    add_intern(db, add_board(db), 1, "toronto", title="Data Analyst Intern")

    rows = db.execute(
        "SELECT area, role, open_postings FROM mart.intern_by_role WHERE area = 'GTA'"
        " ORDER BY sort_order"
    ).fetchall()

    assert len(rows) == 15 and sum(count for *_, count in rows) == 1
    assert ("GTA", "Data & business analysis", 1) in rows
    assert db.execute("SELECT count(*) FROM mart.intern_by_role").fetchone() == (45,)


def test_terms_sort_by_calendar_and_shares_need_ten(db: psycopg.Connection) -> None:
    acme = add_board(db)
    terms = ["Fall 2027", "Winter 2027", "Summer 2027", None, "Winter 2027"]
    for number, term in enumerate(terms, start=1):
        add_intern(db, acme, number, "toronto", start_term=term)

    rows = db.execute(
        "SELECT term, open_postings, share FROM mart.intern_by_term WHERE area = 'GTA'"
        " ORDER BY sort_order"
    ).fetchall()

    assert rows == [
        ("Winter 2027", 2, None),
        ("Summer 2027", 1, None),
        ("Fall 2027", 1, None),
        ("Not stated", 1, None),
    ]  # fmt: skip  (5 postings: too few for shares)


def test_lengths_include_not_stated(db: psycopg.Connection) -> None:
    acme = add_board(db)
    for number, months in enumerate([4, 4, 8, None] + [4] * 6, start=1):
        add_intern(db, acme, number, "toronto", duration_months=months)

    rows = db.execute(
        "SELECT duration, open_postings, share FROM mart.intern_by_duration WHERE area = 'GTA'"
        " ORDER BY sort_order"
    ).fetchall()

    assert rows == [
        ("4 months", 8, Decimal("0.8")),
        ("8 months", 1, Decimal("0.1")),
        ("12 months", 0, Decimal("0")),
        ("16 months", 0, Decimal("0")),
        ("Not stated", 1, Decimal("0.1")),
    ]


def test_pay_is_hourly_cad_and_needs_ten_postings(db: psycopg.Connection) -> None:
    acme = add_board(db)
    hourly = [(20, 20, "CAD", "hour")] * 4 + [(24, 26, "CAD", "hour")] * 5
    for number, (low, high, currency, period) in enumerate(hourly, start=1):
        add_intern(db, acme, number, "toronto", pay_low=low, pay_high=high,
                   pay_currency=currency, pay_period=period)  # fmt: skip
    add_intern(
        db, acme, 20, "toronto", pay_low=60, pay_high=60, pay_currency="USD", pay_period="hour"
    )

    nine = db.execute(
        "SELECT postings, median_hourly_cad FROM mart.intern_pay WHERE area = 'GTA'"
    ).fetchone()
    assert nine == (9, None)  # the USD one is left out, and 9 is one short

    # $41,600 a year is $20 an hour at 2,080 hours.
    add_intern(
        db,
        acme,
        21,
        "toronto",
        pay_low=41_600,
        pay_high=41_600,
        pay_currency="CAD",
        pay_period="year",
    )
    ten = db.execute(
        "SELECT postings, median_hourly_cad, p25_hourly_cad, p75_hourly_cad"
        " FROM mart.intern_pay WHERE area = 'GTA'"
    ).fetchone()
    assert ten == (10, Decimal("22.50"), Decimal("20.00"), Decimal("25.00"))


def test_a_skills_share_counts_only_postings_with_a_description(db: psycopg.Connection) -> None:
    acme = add_board(db)
    for number in range(1, 11):  # 10 described postings, 3 naming Python
        add_intern(db, acme, number, "toronto", skills=["Python", "SQL"] if number <= 3 else [])
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_intern(db, simplify, 1, "toronto", company_name="TD")  # skills NULL: no description

    rows = db.execute(
        "SELECT skill, postings, described_postings, share FROM mart.intern_skills"
        " WHERE area = 'GTA' ORDER BY skill"
    ).fetchall()

    assert rows == [("Python", 3, 10, Decimal("0.3")), ("SQL", 3, 10, Decimal("0.3"))]


def test_employers_are_counted_per_area(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_intern(db, acme, 1, "toronto")
    add_intern(db, acme, 2, "ottawa")
    simplify = add_board(db, "SimplifyJobs internships", source="simplify")
    add_intern(db, simplify, 1, "toronto", company_name="TD")

    rows = db.execute(
        "SELECT area, company, open_postings FROM mart.intern_employers"
        " ORDER BY area_order, company"
    ).fetchall()

    assert rows == [("GTA", "Acme", 1), ("GTA", "TD", 1), ("Ontario", "Acme", 2),
                    ("Ontario", "TD", 1), ("Canada", "Acme", 2), ("Canada", "TD", 1)]  # fmt: skip


# Skill categories (migration 0014).


def test_the_python_and_sql_skill_categories_are_the_same(db: psycopg.Connection) -> None:
    rows = dict(db.execute("SELECT skill, category FROM mart.skill_categories").fetchall())

    assert rows == CATEGORIES  # techjobradar/normalize/skills.py


def test_a_posting_counts_once_per_skill_category(db: psycopg.Connection) -> None:
    acme = add_board(db)
    add_intern(db, acme, 1, "toronto", skills=["Python", "Java", "AWS"])  # 2 languages, 1 cloud
    add_intern(db, acme, 2, "toronto", skills=["React"])
    for number in range(3, 11):
        add_intern(db, acme, number, "toronto", skills=[])  # 10 described in all

    rows = db.execute(
        "SELECT category, postings, described_postings, share FROM mart.intern_skill_categories"
        " WHERE area = 'GTA' AND postings > 0 ORDER BY category_order"
    ).fetchall()

    assert rows == [
        ("Languages", 1, 10, Decimal("0.1")),  # once, though it names two languages
        ("Frontend", 1, 10, Decimal("0.1")),
        ("Cloud", 1, 10, Decimal("0.1")),
    ]
    every = db.execute("SELECT count(*) FROM mart.intern_skill_categories WHERE area = 'GTA'")
    assert every.fetchone() == (12,)  # every category listed, zeros included


def test_each_skill_shows_its_category(db: psycopg.Connection) -> None:
    add_intern(db, add_board(db), 1, "toronto", skills=["React", "PostgreSQL"])

    rows = db.execute(
        "SELECT skill, category FROM mart.intern_skills WHERE area = 'GTA' ORDER BY skill"
    ).fetchall()

    assert rows == [("PostgreSQL", "Databases"), ("React", "Frontend")]
