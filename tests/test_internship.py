"""Prove start terms and durations are read as docs/metrics.md says. The phrases come from real
intern postings in Canada (2026-12-18), including the ones that misled a first version."""

import re
from pathlib import Path

import pytest

from techjobradar.normalize.internship import (
    INTERN_PHRASES,
    duration_months,
    is_internship,
    start_term,
)

MART_OPEN_JOBS = (
    Path(__file__).resolve().parents[1] / "sql/migrations/0008_create_mart_open_jobs.sql"
)


def test_the_python_and_sql_intern_words_are_the_same() -> None:
    # The loader reads terms for is_internship() titles; the views count is_intern_coop ones.
    # If the two lists drift apart, some counted internships would never get a term.
    sql = MART_OPEN_JOBS.read_text(encoding="utf-8")
    match = re.search(r"\(\?:([^)]*)\)\(\?!\\w\)'\s*AS is_intern_coop", sql)
    assert match, "is_intern_coop's phrase list not found in mart.open_jobs' latest migration"
    assert set(match.group(1).split("|")) == set(INTERN_PHRASES)


@pytest.mark.parametrize(
    ("title", "expected"),
    [("Data Engineering Intern", True), ("Co-op Student", True), ("Internal Tools", False)],
)
def test_is_internship(title: str, expected: bool) -> None:
    assert is_internship(title) is expected


@pytest.mark.parametrize(
    ("title", "description", "listed", "expected"),
    [
        ("Software Developer Intern", "", ["Summer 2027"], "Summer 2027"),  # the list says so
        ("Data Intern", "", ["N/A"], None),  # SimplifyJobs' "don't know"
        ("Business Development Intern Spring 2027", "", [], "Spring 2027"),
        ("Software Engineer Co-op (Winter '27)", "", [], "Winter 2027"),
        ("Intern - Fall 26", "", [], "Fall 2026"),
        (
            "Intern",
            "join our team for the Winter 2027 term, starting in January.",
            [],
            "Winter 2027",
        ),
        ("Intern", "internships for the summer of 2027. This is an exceptional", [], "Summer 2027"),
        ("Co-op", "Duration: Fall/Winter 2026 co-op — 8 months", [], "Fall 2026"),
        # A start month becomes its co-op term: January to April is Winter, May to August Summer.
        ("Co-op", "Start Date: May 2027 Duration: 8 or 12 Months", [], "Summer 2027"),
        ("Intern", "a full-time internship beginning Jan 2027 for 4-16 months", [], "Winter 2027"),
        ("Co-op", "for 4 to 8 months starting in January or May 2027", [], "Winter 2027"),
        ("Co-op", "a 4-month term from January to April 2027.", [], "Winter 2027"),
        ("Co-op", "flexible start September 2026", [], "Fall 2026"),
        # When the posting says when you graduate, that isn't when it starts.
        ("ML Intern", "graduating in December 2027 or spring/summer 2028", [], None),
        ("Intern", "We are a fast-growing team.", [], None),
    ],
)
def test_start_term(title: str, description: str, listed: list[str], expected: str | None) -> None:
    assert start_term(title, description, listed) == expected


def test_the_title_wins_over_the_description() -> None:
    assert start_term("Intern, Summer 2027", "starting in January 2027") == "Summer 2027"


@pytest.mark.parametrize(
    ("title", "description", "expected"),
    [
        ("Software Engineering Co-op (8 months)", "", 8),
        ("Intern - 4-Month", "", 4),
        ("Co-op", "Duration: 8 months Employment type: Internship", 8),
        ("Co-op", "students available for an 8-month co-op term", 8),
        ("Co-op", "This is a 4-month position from January to April 2027.", 4),
        ("Co-op", "This is a 4 month assignment, 40 hours per week", 4),
        ("Intern", "$6000.00 Canadian dollars per month for 4 months", 4),
        ("Intern", "Term Length: 8 or 12 months", 8),  # a range counts as its first number
        ("Intern", "a full-time internship beginning Jan 2027 for 4-16 months", 4),
        ("Co-op", "for 4 to 8 months starting in January", 4),
        ("Co-op", "both 4-month and 8-month contracts are available", 4),
        ("Co-op", "the program's 8-month applied research internship", 8),
        ("Intern", "Have you interviewed with us in the past 12 months?", None),  # not the length
        ("Intern", "Paid parental leave of 12 months", None),
        ("Intern", "12 months of relevant internship experience", None),  # a requirement
        ("Intern", "", None),
    ],
)
def test_duration_months(title: str, description: str, expected: int | None) -> None:
    assert duration_months(title, description) == expected
