"""Prove each ATS's raw jobs become the same Posting fields, and that bad jobs are refused."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from techjobradar.connectors import CONNECTORS
from techjobradar.normalize.pay import Pay
from techjobradar.normalize.postings import InvalidPosting, Posting, read_posting

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_FILES = {
    "greenhouse": "greenhouse/jobs.json",
    "lever": "lever/postings.json",
    "ashby": "ashby/job_board.json",
    "workable": "workable/widget.json",
    "simplify": "simplify/listings.json",
}


def fixture_jobs(source: str) -> list[Any]:
    """Return the jobs in a source's saved API response."""
    payload = json.loads((FIXTURES / FIXTURE_FILES[source]).read_text(encoding="utf-8"))
    return CONNECTORS[source].extract_jobs(payload)


def test_a_greenhouse_job() -> None:
    assert read_posting("greenhouse", fixture_jobs("greenhouse")[0]) == Posting(
        source_job_id="8917177002",  # an integer in the API, text here
        title="Associate Commercial Counsel",
        location="San Francisco Bay Area",
        department="Legal",
        employment_type=None,  # Greenhouse has no such field
        workplace_type=None,
        url="https://job-boards.greenhouse.io/discord/jobs/8917177002",
        posted_at=datetime(2026, 11, 3, 16, 27, 16, tzinfo=UTC),  # 11:27:16-05:00
        in_canada=False,
        in_ontario=False,
        remote=False,  # no workplace type, and no location text says remote
        # "Base Salary" names no period; 22,500,000 cents is $225,000, so yearly by its size.
        pay=Pay(200_000.0, 225_000.0, "USD", "year"),
    )


def test_a_lever_posting() -> None:
    assert read_posting("lever", fixture_jobs("lever")[0]) == Posting(
        source_job_id="0ccbe620-a3ef-41d1-a5c4-68e56b3c91d0",
        title="American Tech Fellowship",  # Lever calls the title "text"
        location="North America",
        department="Business Development",  # no department, so the team
        employment_type="Scholarship",
        workplace_type="remote",
        url="https://jobs.lever.co/palantir/0ccbe620-a3ef-41d1-a5c4-68e56b3c91d0",
        posted_at=datetime(2025, 6, 17, 0, 16, 14, 985000, tzinfo=UTC),  # from milliseconds
        in_canada=False,  # "North America" with the country US
        in_ontario=False,
        remote=True,
    )


def test_an_ashby_job() -> None:
    assert read_posting("ashby", fixture_jobs("ashby")[0]) == Posting(
        source_job_id="12f8f208-0b9c-4569-bb3d-41c8a197029e",
        title="Senior / Staff Product Engineer",
        location="North America",
        department="Product",
        employment_type="FullTime",
        workplace_type="remote",  # "Remote" in the API
        url="https://jobs.ashbyhq.com/linear/12f8f208-0b9c-4569-bb3d-41c8a197029e",
        posted_at=datetime(2026, 3, 4, 2, 8, 44, 483000, tzinfo=UTC),
        in_canada=False,  # "North America" with the country United States
        in_ontario=False,
        remote=True,
        pay=Pay(240_000.0, 320_000.0, "USD", "year"),  # the "Salary" component, "1 YEAR"
    )


def test_a_workable_job() -> None:
    assert read_posting("workable", fixture_jobs("workable")[2]) == Posting(
        source_job_id="CB353D4964",  # Workable calls the id "shortcode"
        title="Contract Manager",
        location="Toronto, Ontario, Canada",  # written from city, region and country
        department="Offerings & Transformation",
        employment_type="Full-time",
        workplace_type="remote",  # telecommuting true
        url="https://apply.workable.com/j/CB353D4964",
        posted_at=datetime(2026, 11, 3, tzinfo=UTC),  # "2026-11-03": only the day, so midnight
        in_canada=True,
        in_ontario=True,
        remote=True,
        in_gta=True,
    )


def test_workable_jobs_name_every_place_and_say_only_whether_they_are_remote() -> None:
    postings = [read_posting("workable", job) for job in fixture_jobs("workable")]

    assert [(p.location, p.workplace_type, p.remote, p.in_canada) for p in postings] == [
        # telecommuting false: not remote, but whether on-site or hybrid isn't said
        ("Montreal, Quebec, Canada", None, False, True),
        # listed once for each place in the response, and joined by the connector
        (
            "Boston, Massachusetts, United States; Hartford, Connecticut, United States",
            "remote",
            True,
            False,
        ),
        ("Toronto, Ontario, Canada", "remote", True, True),
        ("London, England, United Kingdom", None, False, False),
    ]


def test_a_workable_job_is_known_by_its_shortcode() -> None:
    assert read_posting("workable", {"shortcode": "54A244302B", "title": "T"}).source_job_id == (
        "54A244302B"
    )
    with pytest.raises(InvalidPosting, match="no id"):
        read_posting("workable", {"id": "54A244302B", "title": "T"})  # Workable has no "id"


def test_a_workable_internships_description_is_read() -> None:
    intern = {
        "shortcode": "A1",
        "title": "Data Engineering Intern",
        "description": "<p>Python &amp; SQL, for an 8-month co-op starting in Summer 2027.</p>",
    }

    posting = read_posting("workable", intern)

    assert (posting.skills, posting.duration_months, posting.start_term) == (
        ["Python", "SQL"],
        8,
        "Summer 2027",
    )
    assert posting.pay is None  # Workable gives no pay


def test_a_simplify_posting() -> None:
    assert read_posting("simplify", fixture_jobs("simplify")[0]) == Posting(
        source_job_id="f7cc19dd-1e8d-4f32-a9ba-f7c2c99e2710",
        title="Associate Analog Design Engineer",
        location="Ottawa, ON, Canada",
        department="Hardware",  # SimplifyJobs' category
        employment_type=None,  # the lists don't say
        workplace_type=None,
        url="https://semtech.wd1.myworkdayjobs.com/SemtechCareers/job/CAN---Ottawa-ON/Associate-Analog-Design-Engineer_REQ3486",
        posted_at=datetime(2026, 7, 15, tzinfo=UTC),  # from Unix seconds, 1784073600
        in_canada=True,
        in_ontario=True,
        remote=False,
        company_name="Semtech",  # the employer, not the list
    )


def test_a_remote_simplify_posting_in_canada() -> None:
    job = {
        "id": "a",
        "title": "Data Engineer Intern",
        "company_name": "Acme",
        "locations": ["Remote in Canada", "Toronto, ON, Canada"],
    }

    posting = read_posting("simplify", job)

    assert posting.location == "Remote in Canada; Toronto, ON, Canada"
    assert (posting.in_canada, posting.in_ontario, posting.remote) == (True, True, True)


def test_only_simplify_postings_carry_an_employer() -> None:
    # On the other sources the board is the employer: core.companies holds its name.
    for source in (source for source in FIXTURE_FILES if source != "simplify"):
        assert {read_posting(source, job).company_name for job in fixture_jobs(source)} == {None}


@pytest.mark.parametrize("source", FIXTURE_FILES)
def test_every_saved_job_can_be_read(source: str) -> None:
    jobs = fixture_jobs(source)

    postings = [read_posting(source, job) for job in jobs]

    assert len({posting.source_job_id for posting in postings}) == len(jobs)


def test_text_is_tidied() -> None:
    job = {"id": 7, "title": "  Data\n   Engineer\x00 ", "location": {"name": " Toronto,  ON "}}

    posting = read_posting("greenhouse", job)

    assert (posting.title, posting.location) == ("Data Engineer", "Toronto, ON")


@pytest.mark.parametrize(
    ("written", "stored"),
    [("OnSite", "onsite"), ("on-site", "onsite"), ("Remote", "remote"), ("hybrid", "hybrid")],
)
def test_workplace_types_are_spelled_one_way(written: str, stored: str) -> None:
    job = {"id": "a", "text": "Data Engineer", "workplaceType": written}

    assert read_posting("lever", job).workplace_type == stored


def test_several_locations_are_joined_once_each() -> None:
    lever = {
        "id": "a",
        "text": "Data Engineer",
        "categories": {"allLocations": ["Toronto, ON", "Remote - Canada", "Toronto, ON"]},
    }
    ashby = {
        "id": "b",
        "title": "Data Engineer",
        "location": "Toronto",
        "secondaryLocations": [{"location": "Vancouver"}, {"location": None}],
    }

    assert read_posting("lever", lever).location == "Toronto, ON; Remote - Canada"
    assert read_posting("ashby", ashby).location == "Toronto; Vancouver"


@pytest.mark.parametrize(
    ("job", "reason"),
    [
        ({"title": "Data Engineer"}, "no id"),
        ({"id": True, "title": "Data Engineer"}, "no id"),  # True is an int in Python
        ({"id": "  ", "title": "Data Engineer"}, "no id"),
        ({"id": 7}, "no title"),
        ({"id": 7, "title": " \n "}, "no title"),
        (["not", "a", "job"], "not a JSON object but list"),
    ],
)
def test_a_job_without_an_id_or_title_is_refused(job: Any, reason: str) -> None:
    with pytest.raises(InvalidPosting, match=reason):
        read_posting("greenhouse", job)


@pytest.mark.parametrize(
    ("source", "job"),
    [
        ("greenhouse", {"id": 7, "title": "T", "first_published": "not a date"}),
        ("greenhouse", {"id": 7, "title": "T", "first_published": "2026-11-03T11:27:16"}),
        ("lever", {"id": "a", "text": "T", "createdAt": "1750119374985"}),  # text, not a number
        ("simplify", {"id": "a", "title": "T", "date_posted": "1784073600"}),  # text too
        ("ashby", {"id": "b", "title": "T", "publishedAt": None}),
        ("workable", {"shortcode": "A1", "title": "T", "published_on": "20 Nov 2024"}),
        ("workable", {"shortcode": "A1", "title": "T", "published_on": "2024-02-30"}),
        ("workable", {"shortcode": "A1", "title": "T", "published_on": 20241120}),
    ],
)
def test_odd_dates_are_left_empty(source: str, job: dict[str, Any]) -> None:
    assert read_posting(source, job).posted_at is None


def test_where_a_job_is_comes_from_every_location_field() -> None:
    # Real case (Affirm, Step 4 data): the location text says "Remote US", and only the
    # offices show the job is open in Canada too. The stored location keeps only the text.
    affirm = {
        "id": 7,
        "title": "Software Engineer I, Backend",
        "location": {"name": "Remote US"},
        "offices": [{"name": "Remote Canada"}, {"name": "Remote US"}],
    }
    # Ashby can name the province only in the address.
    hybrid_in_ontario = {
        "id": "b",
        "title": "Data Engineer",
        "location": "Canada",
        "address": {"postalAddress": {"addressCountry": "Canada", "addressRegion": "Ontario"}},
        "workplaceType": "Hybrid",
    }

    greenhouse = read_posting("greenhouse", affirm)
    ashby = read_posting("ashby", hybrid_in_ontario)

    assert greenhouse.location == "Remote US"
    assert (greenhouse.in_canada, greenhouse.in_ontario, greenhouse.remote) == (True, False, True)
    assert (ashby.in_canada, ashby.in_ontario, ashby.remote) == (True, True, False)
