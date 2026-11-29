"""Prove each connector reads its real API responses and classifies every outcome.

The fixtures are real responses, trimmed (see tests/fixtures/README.md). respx stands in
for the APIs, so no real network is used, and sleep=waits.append records retry waits
instead of really waiting.
"""

import json
from collections.abc import Iterator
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

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "example-board"

CONNECTORS = [
    pytest.param(GreenhouseConnector(), id="greenhouse"),
    pytest.param(LeverConnector(), id="lever"),
    pytest.param(AshbyConnector(), id="ashby"),
]

# Saved responses per source: (list response, board-doesn't-exist response, jobs in the list).
SAVED = {
    "greenhouse": ("greenhouse/jobs.json", "greenhouse/not_found.json", 3),
    "lever": ("lever/postings.json", "lever/not_found.json", 3),
    "ashby": ("ashby/job_board.json", "ashby/not_found.txt", 2),
}

# An existing board with no open jobs. Written by hand: no empty board was sampled.
EMPTY_BOARDS: dict[str, Any] = {
    "greenhouse": {"jobs": [], "meta": {"total": 0}},
    "lever": [],
    "ashby": {"apiVersion": "1", "jobs": []},
}

# The requests checked in docs/sources.md. The query parameters are what bring
# descriptions and pay, so losing one would silently lose data.
EXPECTED_URLS = {
    "greenhouse": (
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true&pay_transparency=true"
    ),
    "lever": "https://api.lever.co/v0/postings/acme?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/acme?includeCompensation=true",
}


@pytest.fixture
def client() -> Iterator[httpx.Client]:
    """A plain client; respx answers its requests."""
    with httpx.Client() as new_client:
        yield new_client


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
