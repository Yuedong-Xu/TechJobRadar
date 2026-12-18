"""Prove the HTTP client is polite: it identifies itself, retries wisely and backs off.

respx stands in for the job-board APIs, so no real network is used: a request that
matches no mocked route raises an error. Passing sleep=waits.append records each wait
instead of really waiting, so these tests run in milliseconds.
"""

import httpx
import pytest
import respx

from techjobradar.connectors.http_client import (
    MAX_RETRIES,
    PLACEHOLDER_EMAIL,
    TIMEOUT,
    backoff_delay,
    get_with_retries,
    make_client,
    user_agent,
)

URL = "https://jobs.example.test/board"


@pytest.fixture
def contact_email(monkeypatch: pytest.MonkeyPatch) -> str:
    """Set a fake contact email for one test, so tests never depend on your .env."""
    email = "test@example.org"
    monkeypatch.setenv("TJR_CONTACT_EMAIL", email)
    return email


# --- Contact email and User-Agent ---


def test_user_agent_names_project_and_contact_email(contact_email: str) -> None:
    agent = user_agent()
    assert agent.startswith("TechJobRadar/")
    assert agent.endswith(f"(contact: {contact_email})")


@pytest.mark.parametrize("value", [None, "", PLACEHOLDER_EMAIL])
def test_bad_contact_email_fails_fast(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv("TJR_CONTACT_EMAIL", raising=False)
    else:
        monkeypatch.setenv("TJR_CONTACT_EMAIL", value)
    with pytest.raises(RuntimeError, match="TJR_CONTACT_EMAIL"):
        make_client()


@pytest.mark.usefixtures("contact_email")
def test_client_sends_user_agent_and_uses_timeouts(respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(URL).respond(200)
    with make_client() as polite_client:
        polite_client.get(URL)
        assert polite_client.timeout == TIMEOUT
    assert route.calls.last.request.headers["User-Agent"] == user_agent()


# --- Retries ---


@pytest.mark.parametrize("status", [200, 304, 404])
def test_final_status_is_returned_without_retrying(
    client: httpx.Client, respx_mock: respx.MockRouter, status: int
) -> None:
    route = respx_mock.get(URL).respond(status)
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == status
    assert route.call_count == 1
    assert waits == []


def test_retries_server_error_then_succeeds(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(URL).mock(side_effect=[httpx.Response(503), httpx.Response(200)])
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 200
    assert route.call_count == 2
    assert len(waits) == 1


def test_gives_up_after_max_retries(client: httpx.Client, respx_mock: respx.MockRouter) -> None:
    route = respx_mock.get(URL).respond(500)
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 500
    assert route.call_count == MAX_RETRIES + 1
    assert len(waits) == MAX_RETRIES


def test_extra_headers_join_the_clients_own_on_every_try(respx_mock: respx.MockRouter) -> None:
    # Every try, the last one included, must ask the same question and still say who we are.
    route = respx_mock.get(URL).respond(503)
    waits: list[float] = []

    with httpx.Client(headers={"User-Agent": "TechJobRadar/test"}) as polite_client:
        get_with_retries(polite_client, URL, headers={"If-None-Match": '"v1"'}, sleep=waits.append)

    assert route.call_count == MAX_RETRIES + 1
    for call in route.calls:
        assert call.request.headers["If-None-Match"] == '"v1"'
        assert call.request.headers["User-Agent"] == "TechJobRadar/test"


def test_waits_as_long_as_retry_after_asks(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    too_many = httpx.Response(429, headers={"Retry-After": "2"})  # longer than the backoff
    route = respx_mock.get(URL).mock(side_effect=[too_many, httpx.Response(200)])
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 200
    assert route.call_count == 2
    assert waits == [2]


def test_never_retries_sooner_than_its_own_backoff(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    # Real case (Workable, 2026-12-18): every 429 said "Retry-After: 0" while the limit held.
    too_many = httpx.Response(429, headers={"Retry-After": "0"})
    respx_mock.get(URL).mock(side_effect=[too_many, too_many, httpx.Response(200)])
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 200
    assert len(waits) == 2
    assert 0.5 <= waits[0] <= 1 and 1 <= waits[1] <= 2  # backoff_delay(0) and (1)


def test_gives_up_when_retry_after_is_too_long(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(URL).respond(429, headers={"Retry-After": "3600"})
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 429
    assert route.call_count == 1
    assert waits == []


def test_retries_network_error_then_succeeds(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    timeout = httpx.ConnectTimeout("connect timed out")
    route = respx_mock.get(URL).mock(side_effect=[timeout, httpx.Response(200)])
    waits: list[float] = []

    response = get_with_retries(client, URL, sleep=waits.append)

    assert response.status_code == 200
    assert route.call_count == 2
    assert len(waits) == 1


def test_raises_when_network_keeps_failing(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(URL).mock(side_effect=httpx.ConnectTimeout("connect timed out"))
    waits: list[float] = []

    with pytest.raises(httpx.ConnectTimeout):
        get_with_retries(client, URL, sleep=waits.append)

    assert route.call_count == MAX_RETRIES + 1
    assert len(waits) == MAX_RETRIES


# --- Backoff ---


@pytest.mark.parametrize(
    ("attempt", "low", "high"),
    [(0, 0.5, 1), (1, 1, 2), (2, 2, 4), (5, 15, 30), (10, 15, 30)],
)
def test_backoff_delay_doubles_with_jitter_and_cap(attempt: int, low: float, high: float) -> None:
    delays = [backoff_delay(attempt) for _ in range(1000)]
    assert all(low <= delay <= high for delay in delays)
    assert len(set(delays)) > 1, "no jitter: every wait was the same"
