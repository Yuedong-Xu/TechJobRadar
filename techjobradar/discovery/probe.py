"""Find the job boards each seed company has.

For each seed:
- If its careers_url names a board on a supported ATS, check that board.
- If the link points to a system we don't fetch, such as Workday, note that.
- Otherwise guess tokens from the company name and try them on every supported ATS but
  the links-only ones (LINKS_ONLY), keeping the first token that finds a board on each ATS.

Requests to the same ATS are at least a second apart, Workable's five (PLAN §1.1: probe
slowly). Every board found comes with hints that help a person check it belongs to the right
company.
"""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

import httpx

from techjobradar.config import Seed
from techjobradar.connectors import ATS_CONNECTORS
from techjobradar.connectors.base import Connector, FetchResult
from techjobradar.discovery.links import parse_board_link
from techjobradar.discovery.tokens import candidate_tokens
from techjobradar.normalize.fields import strings
from techjobradar.normalize.location import is_in_canada, job_place

# The least time between two requests to the same ATS, in seconds, for discover and fetch.
SECONDS_BETWEEN_REQUESTS = 1.0
# ATSs that need more. Workable answered 429 to discovery's guesses at about one request every
# 2 to 3 seconds (2026-12-18), then took one every 4 seconds for 4 minutes without one.
SLOWER_ATS: dict[str, float] = {"workable": 5.0}

NOT_TRIED = "not tried: it answered HTTP 429 earlier in this run"

# ATSs whose boards come only from links, never from a token guessed from a company name.
# Workable (decided 2026-12-18): 10 of the first 18 guesses found accounts that exist but
# are empty (rbc, td, bmo...), surely not those companies', none found a real board, and
# every guess spends its tight rate limit. Its 241 boards in the SimplifyJobs lists come
# with links.
LINKS_ONLY = frozenset({"workable"})


def guessed_ats(connectors: Mapping[str, Connector] = ATS_CONNECTORS) -> list[str]:
    """Return the ATSs a seed known only by its name is tried on, in order."""
    return [source for source in connectors if source not in LINKS_ONLY]


class Throttle:
    """Pace the requests to each ATS in one run, and stop asking an ATS that has had enough.

    - Requests to the same ATS are SECONDS_BETWEEN_REQUESTS apart, or its SLOWER_ATS gap.
      interval, if given, is the gap for every ATS instead (tests pass 0 to never wait).
    - An ATS that still answers 429 (too many requests) after the client's retries rests
      for the rest of the run: it gets no more requests, and what it wasn't asked is tried
      in the next run. The limit isn't documented, so stopping at the first sign of it is
      the only pace sure to be polite.
    """

    def __init__(
        self,
        interval: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self.last_request: dict[str, float] = {}  # source -> clock time of its last request
        self.resting: set[str] = set()  # ATSs that answered 429 in this run

    def rest(self, source: str) -> None:
        """Send no more requests to source in this run: it answered 429 after every retry."""
        self.resting.add(source)

    def gap(self, source: str) -> float:
        """Return the least time, in seconds, between two requests to source."""
        if self.interval is not None:
            return self.interval
        return SLOWER_ATS.get(source, SECONDS_BETWEEN_REQUESTS)

    def wait(self, source: str) -> None:
        """Sleep if the last request to source was less than its gap ago."""
        last = self.last_request.get(source)
        if last is not None:
            remaining = self.gap(source) - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
        self.last_request[source] = self.clock()


@dataclass(frozen=True)
class Board:
    """A board that exists, with hints for checking it belongs to the right company."""

    source: str
    token: str
    jobs: int
    canada_jobs: int  # jobs in Canada or remote for Canada (normalize/location.py)
    locations: list[str]  # up to three example locations
    board_name: str | None  # the company name the board shows, where the API gives one


@dataclass
class SeedReport:
    """What discovery found for one seed."""

    seed: Seed
    boards: list[Board] = field(default_factory=list)
    tried: list[str] = field(default_factory=list)  # "source/token" for every request made
    errors: list[str] = field(default_factory=list)  # requests that failed, and why
    note: str | None = None  # why nothing was tried, when nothing was


def probe_seed(
    seed: Seed,
    client: httpx.Client,
    throttle: Throttle,
    *,
    connectors: Mapping[str, Connector] = ATS_CONNECTORS,
    sleep: Callable[[float], None] = time.sleep,
) -> SeedReport:
    """Find the boards one seed has. sleep is what waits between retries of a request."""
    report = SeedReport(seed)
    link = parse_board_link(str(seed.careers_url)) if seed.careers_url else None

    if link is not None and not link.supported:
        report.note = f"careers_url is a {link.source} site, which isn't supported yet"
        return report
    if link is not None and link.token is not None:
        attempts = [(connectors[link.source], [link.token])]
    else:
        tokens = candidate_tokens(seed.name)
        if not tokens:
            report.note = "no token can be made from this name"
            return report
        attempts = [(connectors[source], tokens) for source in guessed_ats(connectors)]

    for connector, tokens in attempts:
        for token in tokens:
            if connector.source in throttle.resting:
                # An error, so the seed is probed again next run (progress.py).
                report.errors.append(f"{connector.source}/{token}: {NOT_TRIED}")
                break
            throttle.wait(connector.source)
            result = connector.fetch(client, token, sleep=sleep)
            report.tried.append(f"{connector.source}/{token}")
            if result.status in ("success", "empty"):
                report.boards.append(_board(connector, result))
                break  # one board per ATS is enough; skip the other guesses
            if result.status == "failed":
                report.errors.append(f"{connector.source}/{token}: {result.error}")
                if result.http_status == 429:
                    throttle.rest(connector.source)
    return report


def _board(connector: Connector, result: FetchResult) -> Board:
    """Build a Board, with its review hints, from a fetch that found the board."""
    jobs = connector.extract_jobs(result.payload)
    places = [job_place(connector.source, job) for job in jobs]
    examples = [place.texts[0] for place in places if place.texts]
    return Board(
        source=result.source,
        token=result.token,
        jobs=len(jobs),
        canada_jobs=sum(1 for place in places if is_in_canada(place)),
        locations=list(dict.fromkeys(examples))[:3],  # distinct, in order, at most three
        board_name=_board_name(result.payload, jobs),
    )


def _board_name(payload: Any, jobs: list[Any]) -> str | None:
    """Return the company name the board shows, where the API gives one: Workable names the
    account at the top of the response, Greenhouse names the company on each job."""
    names = strings([payload.get("name")]) if isinstance(payload, dict) else ()
    if names:
        return names[0]
    for job in jobs:
        if isinstance(job, dict) and job.get("company_name"):
            return job["company_name"]
    return None
