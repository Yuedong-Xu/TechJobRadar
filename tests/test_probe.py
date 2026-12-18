"""Prove discovery checks the right boards, spaces its requests, and reports what it found.

respx answers every request. Any request a test didn't expect fails that test, which is
how these tests prove that discovery skips the guesses it should skip.
"""

from pathlib import Path
from typing import get_args

import httpx
import respx

from techjobradar.config import Seed, Source
from techjobradar.connectors import ATS_CONNECTORS, CONNECTORS
from techjobradar.connectors.http_client import MAX_RETRIES
from techjobradar.discovery.links import BOARD_URLS, SUPPORTED_HOSTS
from techjobradar.discovery.probe import NOT_TRIED, Board, SeedReport, Throttle, probe_seed

FIXTURES = Path(__file__).parent / "fixtures"


def url(source: str, token: str) -> str:
    """Return the list URL the connector for source requests for token."""
    return CONNECTORS[source].list_url(token)


def no_sleep(seconds: float) -> None:
    """Stands in for time.sleep, so retries don't really wait."""


def linked(name: str, careers_url: str) -> Seed:
    """Return a seed whose careers_url links to its board."""
    return Seed.model_validate({"group": "tech", "name": name, "careers_url": careers_url})


def probe(seed: Seed, client: httpx.Client) -> SeedReport:
    """Probe one seed without any waiting."""
    return probe_seed(seed, client, Throttle(interval=0), sleep=no_sleep)


class FakeClock:
    """A clock that moves only when a test moves it or when something sleeps on it."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def test_every_source_in_config_has_a_connector() -> None:
    assert set(CONNECTORS) == set(get_args(Source))


def test_discovery_probes_ats_boards_but_never_simplify() -> None:
    # simplify is a list of postings, not a company's board: guessing tokens there is useless.
    assert set(ATS_CONNECTORS) == {"greenhouse", "lever", "ashby", "workable"}
    assert probe_seed.__kwdefaults__["connectors"] is ATS_CONNECTORS


def test_every_supported_link_has_a_board_page_and_a_connector() -> None:
    # A link discovery reads must name a board it can probe, and a page it can link back to.
    assert set(SUPPORTED_HOSTS.values()) == set(BOARD_URLS) == set(ATS_CONNECTORS)


def test_a_link_to_a_supported_board_checks_only_that_board(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    body = (FIXTURES / "lever/postings.json").read_bytes()
    respx_mock.get(url("lever", "palantir")).respond(200, content=body)
    seed = Seed(group="tech", name="Palantir", careers_url="https://jobs.lever.co/palantir")

    report = probe(seed, client)

    assert report.tried == ["lever/palantir"]
    assert [(board.source, board.token, board.jobs) for board in report.boards] == [
        ("lever", "palantir", 3)
    ]


def test_a_link_to_an_unsupported_system_is_noted_not_probed(client: httpx.Client) -> None:
    seed = Seed(group="banks", name="Acme Bank", careers_url="https://acme.wd3.myworkdayjobs.com/x")

    report = probe(seed, client)

    assert report.tried == []
    assert report.boards == []
    assert report.note == "careers_url is a workday site, which isn't supported yet"


def test_a_name_is_tried_on_every_ats_until_each_finds_a_board(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    postings = (FIXTURES / "lever/postings.json").read_bytes()
    respx_mock.get(url("greenhouse", "acmecorp")).respond(404)
    respx_mock.get(url("greenhouse", "acme-corp")).respond(200, json={"jobs": [], "meta": {}})
    respx_mock.get(url("lever", "acmecorp")).respond(200, content=postings)
    respx_mock.get(url("ashby", "acmecorp")).respond(404)
    respx_mock.get(url("ashby", "acme-corp")).respond(404)
    never_guessed = respx_mock.get(url("workable", "acmecorp")).respond(200, json={"jobs": []})

    report = probe(Seed(group="tech", name="Acme Corp"), client)

    assert report.tried == [
        "greenhouse/acmecorp",
        "greenhouse/acme-corp",
        "lever/acmecorp",  # found here, so lever/acme-corp is never requested
        "ashby/acmecorp",
        "ashby/acme-corp",
    ]
    assert never_guessed.call_count == 0  # Workable boards come from links only
    assert [(board.source, board.token, board.jobs) for board in report.boards] == [
        ("greenhouse", "acme-corp", 0),  # an empty board still exists
        ("lever", "acmecorp", 3),
    ]
    assert report.errors == []


def test_a_failed_request_is_recorded_as_an_error(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(url("greenhouse", "acme")).respond(500)
    respx_mock.get(url("lever", "acme")).respond(404)
    respx_mock.get(url("ashby", "acme")).respond(404)

    report = probe(Seed(group="tech", name="Acme"), client)

    assert report.boards == []
    assert report.errors == ["greenhouse/acme: HTTP 500"]


def test_boards_come_with_review_hints(client: httpx.Client, respx_mock: respx.MockRouter) -> None:
    greenhouse_board = {
        "jobs": [
            {"company_name": "Acme", "location": {"name": "Toronto, ON"}},
            {"company_name": "Acme", "location": {"name": "New York, NY"}},
            {"company_name": "Acme", "location": {"name": "Toronto, ON"}},
        ],
        "meta": {"total": 3},
    }
    lever_postings = [
        {"categories": {"location": "Remote", "allLocations": ["Remote", "Vancouver, BC"]}},
        {"categories": {"location": "London"}},
    ]
    ashby_board = {
        "apiVersion": "1",
        "jobs": [{"location": "Remote", "secondaryLocations": [{"location": "Montréal"}]}],
    }
    respx_mock.get(url("greenhouse", "acme")).respond(200, json=greenhouse_board)
    respx_mock.get(url("lever", "acme")).respond(200, json=lever_postings)
    respx_mock.get(url("ashby", "acme")).respond(200, json=ashby_board)

    report = probe(Seed(group="tech", name="Acme"), client)

    assert report.boards == [
        Board(
            "greenhouse",
            "acme",
            jobs=3,
            canada_jobs=2,
            locations=["Toronto, ON", "New York, NY"],
            board_name="Acme",
        ),
        Board(
            "lever", "acme", jobs=2, canada_jobs=1, locations=["Remote", "London"], board_name=None
        ),
        Board("ashby", "acme", jobs=1, canada_jobs=1, locations=["Remote"], board_name=None),
    ]


def test_a_workable_board_comes_from_its_link_with_the_company_name(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    # One job, listed once for each place: only the second entry shows it is in Canada too.
    account = {
        "name": "Acme",
        "description": "",
        "jobs": [
            {"shortcode": "A1", "locations": [{"city": "Boston", "countryCode": "US"}]},
            {"shortcode": "A1", "locations": [{"city": "Toronto", "countryCode": "CA"}]},
        ],
    }
    respx_mock.get(url("workable", "acme")).respond(200, json=account)

    report = probe(linked("Acme", "https://apply.workable.com/acme/"), client)

    assert report.boards == [
        Board("workable", "acme", jobs=1, canada_jobs=1, locations=["Boston"], board_name="Acme")
    ]


def test_throttle_spaces_requests_to_the_same_ats() -> None:
    clock = FakeClock()
    throttle = Throttle(interval=1.0, clock=clock.time, sleep=clock.sleep)

    throttle.wait("greenhouse")  # first request: no wait
    clock.now += 0.25
    throttle.wait("lever")  # another ATS: no wait
    throttle.wait("greenhouse")  # 0.25 s after the last one: wait the other 0.75 s
    clock.now += 5
    throttle.wait("greenhouse")  # long enough ago: no wait

    assert clock.slept == [0.75]


def test_an_ats_that_answers_429_is_asked_no_more_in_the_run(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    # Real case (Workable, 2026-12-18): 429 with "Retry-After: 0" while the limit held.
    limited = respx_mock.get(url("workable", "acme")).respond(429, headers={"Retry-After": "0"})
    not_asked = respx_mock.get(url("workable", "beta")).respond(404)
    respx_mock.get(url("greenhouse", "gamma")).respond(200, json={"jobs": [], "meta": {}})
    throttle = Throttle(interval=0)  # one run: the same throttle for every seed

    def run(name: str, link: str) -> SeedReport:
        return probe_seed(linked(name, link), client, throttle, sleep=no_sleep)

    acme = run("Acme", "https://apply.workable.com/acme/")
    beta = run("Beta", "https://apply.workable.com/beta/")
    gamma = run("Gamma", "https://job-boards.greenhouse.io/gamma")

    assert acme.errors == ["workable/acme: HTTP 429"]
    assert limited.call_count == MAX_RETRIES + 1  # the client's own retries, then it rests
    # Workable isn't asked again, and the error gets Beta probed next run.
    assert (beta.tried, beta.errors) == ([], [f"workable/beta: {NOT_TRIED}"])
    assert not_asked.call_count == 0
    assert [board.token for board in gamma.boards] == ["gamma"]  # other ATSs go on


def test_workable_gets_a_longer_gap_than_the_other_ats() -> None:
    clock = FakeClock()
    throttle = Throttle(clock=clock.time, sleep=clock.sleep)  # each ATS's own gap

    throttle.wait("workable")
    throttle.wait("greenhouse")
    clock.now += 2
    throttle.wait("greenhouse")  # 2 s later: more than Greenhouse's 1 s, no wait
    throttle.wait("workable")  # 2 s later: Workable needs 5, so wait the other 3

    assert clock.slept == [3]
