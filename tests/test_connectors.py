"""Prove each connector reads its real API responses and classifies every outcome.

The fixtures are real responses, trimmed (see tests/fixtures/README.md). respx stands in
for the APIs, so no real network is used, and sleep=waits.append records retry waits
instead of really waiting.
"""

import copy
import json
from datetime import UTC
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from techjobradar.connectors.ashby import AshbyConnector
from techjobradar.connectors.base import Connector, classify
from techjobradar.connectors.greenhouse import GreenhouseConnector
from techjobradar.connectors.http_client import MAX_RETRIES
from techjobradar.connectors.lever import LeverConnector
from techjobradar.connectors.simplify import SimplifyConnector
from techjobradar.connectors.workable import WorkableConnector

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "example-board"

CONNECTORS = [
    pytest.param(GreenhouseConnector(), id="greenhouse"),
    pytest.param(LeverConnector(), id="lever"),
    pytest.param(AshbyConnector(), id="ashby"),
    pytest.param(WorkableConnector(), id="workable"),
    pytest.param(SimplifyConnector(), id="simplify"),
]

# Saved responses per source: (list response, board-doesn't-exist response, jobs in the list).
SAVED = {
    "greenhouse": ("greenhouse/jobs.json", "greenhouse/not_found.json", 3),
    "lever": ("lever/postings.json", "lever/not_found.json", 3),
    "ashby": ("ashby/job_board.json", "ashby/not_found.txt", 2),
    # 5 entries, 4 jobs: one job is listed once for each of its two places.
    "workable": ("workable/widget.json", "workable/not_found.txt", 4),
    # 4 postings, 3 kept: one is closed. The one on Greenhouse is on its EU instance, which
    # isn't fetched directly, so it is kept with the two Workday postings.
    "simplify": ("simplify/listings.json", "simplify/not_found.txt", 3),
}

# An existing board with no open jobs. Written by hand: no empty board was sampled.
EMPTY_BOARDS: dict[str, Any] = {
    "greenhouse": {"jobs": [], "meta": {"total": 0}},
    "lever": [],
    "ashby": {"apiVersion": "1", "jobs": []},
    "workable": {"name": "Acme", "description": "", "jobs": []},
    "simplify": [],
}

# The requests checked in docs/sources.md. The query parameters are what bring
# descriptions and pay, so losing one would silently lose data.
EXPECTED_URLS = {
    "greenhouse": (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true&pay_transparency=true"
    ),
    "lever": "https://api.lever.co/v0/postings/acme?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/acme?details=true",
    "simplify": (
        "https://raw.githubusercontent.com/SimplifyJobs/acme/dev/.github/scripts/listings.json"
    ),
}


# --- The request each connector sends ---


@pytest.mark.parametrize("connector", CONNECTORS)
def test_list_url_is_the_checked_request(connector: Connector) -> None:
    assert connector.list_url("acme") == EXPECTED_URLS[connector.source]


# --- One test per outcome, for every connector ---


@pytest.mark.parametrize("connector", CONNECTORS)
def test_real_list_response_is_success(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector
) -> None:
    list_file, _, job_count = SAVED[connector.source]
    body = (FIXTURES / list_file).read_bytes()
    respx_mock.get(connector.list_url(TOKEN)).respond(200, content=body)

    result = connector.fetch(client, TOKEN)

    assert result.status == "success"
    assert result.http_status == 200
    assert result.job_count == job_count
    assert result.payload == json.loads(body)  # raw data, untouched
    assert result.error is None
    assert (result.source, result.token) == (connector.source, TOKEN)
    assert result.fetched_at.tzinfo == UTC


@pytest.mark.parametrize("connector", CONNECTORS)
def test_missing_board_is_not_found(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector
) -> None:
    _, not_found_file, _ = SAVED[connector.source]
    body = (FIXTURES / not_found_file).read_bytes()
    respx_mock.get(connector.list_url(TOKEN)).respond(404, content=body)

    result = connector.fetch(client, TOKEN)

    assert result.status == "not_found"
    assert result.http_status == 404
    assert result.job_count is None
    assert result.payload is None


@pytest.mark.parametrize("connector", CONNECTORS)
def test_board_with_no_jobs_is_empty(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector
) -> None:
    respx_mock.get(connector.list_url(TOKEN)).respond(200, json=EMPTY_BOARDS[connector.source])

    result = connector.fetch(client, TOKEN)

    assert result.status == "empty"
    assert result.job_count == 0


@pytest.mark.parametrize(
    "body",
    ["<html>Down for maintenance</html>", '{"unexpected": true}'],
    ids=["html_page", "json_without_jobs"],
)
@pytest.mark.parametrize("connector", CONNECTORS)
def test_unexpected_body_is_failed(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector, body: str
) -> None:
    respx_mock.get(connector.list_url(TOKEN)).respond(200, text=body)

    result = connector.fetch(client, TOKEN)

    assert result.status == "failed"
    assert result.http_status == 200
    assert result.error is not None
    assert result.error.startswith("Unexpected response body")


@pytest.mark.parametrize("connector", CONNECTORS)
def test_server_error_after_retries_is_failed(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector
) -> None:
    route = respx_mock.get(connector.list_url(TOKEN)).respond(500)
    waits: list[float] = []

    result = connector.fetch(client, TOKEN, sleep=waits.append)

    assert result.status == "failed"
    assert result.http_status == 500
    assert result.error == "HTTP 500"
    assert route.call_count == MAX_RETRIES + 1


@pytest.mark.parametrize("connector", CONNECTORS)
def test_network_error_is_failed_not_raised(
    client: httpx.Client, respx_mock: respx.MockRouter, connector: Connector
) -> None:
    respx_mock.get(connector.list_url(TOKEN)).mock(side_effect=httpx.ConnectError("no route"))
    waits: list[float] = []

    result = connector.fetch(client, TOKEN, sleep=waits.append)

    assert result.status == "failed"
    assert result.http_status is None
    assert result.error == "ConnectError: no route"
    assert len(waits) == MAX_RETRIES


# --- simplify: which postings of a list are kept ---


def _posting(**changes: Any) -> dict[str, Any]:
    """Return one well-formed SimplifyJobs posting (every field we read), with changes."""
    posting = {
        "id": "p1",
        "title": "Data Engineer",
        "url": "https://acme.wd3.myworkdayjobs.com/External/job/Toronto/Data-Engineer_R1",
        "company_name": "Acme",
        "locations": ["Toronto, ON, Canada"],
        "active": True,
        "is_visible": True,
        "date_posted": 1784073600,
    }
    return posting | changes


@pytest.mark.parametrize(
    ("changes", "kept"),
    [
        ({}, True),
        ({"url": "https://wd5.myworkdaysite.com/recruiting/acme/careers/job/R1"}, True),
        ({"url": "https://jobs.smartrecruiters.com/Acme/744000012345678-data-analyst"}, True),
        ({"url": "https://careers-acme.icims.com/jobs/48349/job"}, True),
        ({"url": "https://job-boards.eu.greenhouse.io/acme/jobs/1"}, True),  # EU: not fetched
        # A SuccessFactors job page on the company's own domain: SuccessFactors' own site.
        ({"url": "https://jobs.acme.com/job/Toronto-Data-Analyst-ON/608855217/"}, True),
        ({"active": False}, False),  # closed: SimplifyJobs keeps closed postings in the file
        ({"is_visible": False}, False),  # hidden from the list
        # Fetched directly: keeping these would load each posting twice.
        ({"url": "https://job-boards.greenhouse.io/acme/jobs/1"}, False),
        ({"url": "https://jobs.lever.co/acme/6ed76ce8-4156-4b60"}, False),
        ({"url": "https://jobs.ashbyhq.com/acme/1b2c3d4e"}, False),
        ({"url": "https://apply.workable.com/acme/j/0E7B5F4B21/"}, False),
        # A company's own site may front a board we fetch directly (stripe.com: Greenhouse).
        ({"url": "https://acme.com/careers/1"}, False),
    ],
    ids=[
        "workday",
        "workday_site",
        "smartrecruiters",
        "icims",
        "greenhouse_eu",
        "successfactors_page",
        "closed",
        "hidden",
        "greenhouse",
        "lever",
        "ashby",
        "workable",
        "own_site",
    ],
)
def test_simplify_keeps_open_visible_postings_on_systems_not_fetched(
    changes: dict[str, Any], kept: bool
) -> None:
    posting = _posting(**changes)
    assert SimplifyConnector().extract_jobs([posting]) == ([posting] if kept else [])


# --- simplify: a change in the file's format fails loudly ---


def _saved_listings() -> list[dict[str, Any]]:
    return json.loads((FIXTURES / "simplify/listings.json").read_text())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            lambda p: p.update(link=p.pop("url")),  # "url" renamed to "link"
            "format changed: 'url' is missing or not a str in 4 of 4 postings",
        ),
        (
            lambda p: p.update(locations="; ".join(p["locations"])),  # a list becomes text
            "format changed: 'locations' is missing or not a list in 4 of 4 postings",
        ),
        (
            lambda p: p.update(active=str(p["active"]).lower()),  # true becomes "true"
            "format changed: 'active' is missing or not a bool in 4 of 4 postings",
        ),
    ],
    ids=["renamed_field", "list_became_text", "bool_became_text"],
)
def test_simplify_format_change_is_a_failed_fetch(
    client: httpx.Client, respx_mock: respx.MockRouter, change: Any, message: str
) -> None:
    connector = SimplifyConnector()
    listings = _saved_listings()
    for posting in listings:
        change(posting)
    respx_mock.get(connector.list_url(TOKEN)).respond(200, json=listings)

    result = connector.fetch(client, TOKEN)

    # failed, not empty: an empty board could close postings, a failed fetch closes none.
    assert result.status == "failed"
    assert result.error == f"Unexpected response body: ValueError: {message}"


def test_simplify_a_few_broken_rows_are_left_out_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    good = [_posting(id=f"p{n}") for n in range(3)]
    broken = _posting(id="p9")
    del broken["company_name"]

    with caplog.at_level("WARNING"):
        kept = SimplifyConnector().extract_jobs([*good, broken])

    assert kept == good  # 1 of 4 bad is a broken row, not a format change
    assert [(r.field, r.postings) for r in caplog.records] == [("company_name", 1)]


def test_simplify_more_than_half_broken_is_a_format_change() -> None:
    postings = [_posting(id=f"p{n}") for n in range(4)]
    for posting in postings[:3]:
        del posting["title"]

    with pytest.raises(ValueError, match="'title' is missing or not a str in 3 of 4"):
        SimplifyConnector().extract_jobs(postings)


# --- workable: a job listed once per location becomes one job ---


def _saved_widget() -> dict[str, Any]:
    """Return the saved Workable response: Genetec's jobs, as the API sent them."""
    return json.loads((FIXTURES / "workable/widget.json").read_text(encoding="utf-8"))


def test_workable_joins_a_job_listed_once_for_each_place() -> None:
    jobs = WorkableConnector().extract_jobs(_saved_widget())

    # Four jobs, in the order the API first lists them; the Boston and Hartford entries share
    # a shortcode, so they are one job that keeps both places.
    assert [job["shortcode"] for job in jobs] == [
        "54A244302B",
        "7C7D011B1A",
        "CB353D4964",
        "796B7C5211",
    ]
    assert [place["city"] for place in jobs[1]["locations"]] == ["Boston", "Hartford"]
    assert [place["city"] for place in jobs[2]["locations"]] == ["Toronto"]


def test_workable_leaves_the_saved_payload_as_it_came() -> None:
    payload = _saved_widget()
    before = copy.deepcopy(payload)

    WorkableConnector().extract_jobs(payload)

    assert payload == before  # the raw file must hold what the API sent, not our joined jobs


def test_workable_passes_on_a_job_without_a_shortcode() -> None:
    nameless = {"title": "Data Engineer", "locations": []}
    payload = {"name": "Acme", "jobs": [nameless, {"shortcode": "A1", "title": "Analyst"}]}

    jobs = WorkableConnector().extract_jobs(payload)

    # Kept as it is, not dropped: the loader skips a job without an id and logs why (rule 8).
    assert jobs[0] == nameless
    assert len(jobs) == 2


# --- classify, the status rule ---


@pytest.mark.parametrize(
    ("http_status", "jobs", "expected"),
    [
        (200, [{"id": 1}], "success"),
        (200, [], "empty"),
        (200, None, "failed"),
        (404, None, "not_found"),
        (500, None, "failed"),
        (429, None, "failed"),
        (None, None, "failed"),
    ],
)
def test_classify(http_status: int | None, jobs: list[Any] | None, expected: str) -> None:
    assert classify(http_status, jobs) == expected
