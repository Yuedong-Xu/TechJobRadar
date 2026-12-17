"""Prove the mart views count what docs/metrics.md says they count.

Each test writes rows straight into core.companies and core.jobs (the loader has its own tests
in test_load.py), so every edge case can be set up exactly, then reads the views.
"""

from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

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
