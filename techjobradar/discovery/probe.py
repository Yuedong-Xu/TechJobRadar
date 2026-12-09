"""Find the job boards each seed company has.

For each seed:
- If its careers_url names a Greenhouse, Lever or Ashby board, check that board.
- If the link points to a system we don't fetch, such as Workday, note that.
- Otherwise guess tokens from the company name and try them on every supported ATS,
  keeping the first token that finds a board on each ATS.

Requests to the same ATS are at least a second apart (PLAN §1.1: probe slowly). Every board
found comes with hints that help a person check it belongs to the right company.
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
from techjobradar.normalize.location import is_in_canada, job_place

SECONDS_BETWEEN_REQUESTS = 1.0  # to the same ATS


class Throttle:
    """Keep requests to the same ATS at least `interval` seconds apart."""

    def __init__(
        self,
        interval: float = SECONDS_BETWEEN_REQUESTS,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.interval = interval
        self.clock = clock
        self.sleep = sleep
        self.last_request: dict[str, float] = {}  # source -> clock time of its last request

    def wait(self, source: str) -> None:
        """Sleep if the last request to source was less than `interval` seconds ago."""
        last = self.last_request.get(source)
        if last is not None:
            remaining = self.interval - (self.clock() - last)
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
        attempts = [(connector, tokens) for connector in connectors.values()]

    for connector, tokens in attempts:
        for token in tokens:
            throttle.wait(connector.source)
            result = connector.fetch(client, token, sleep=sleep)
            report.tried.append(f"{connector.source}/{token}")
            if result.status in ("success", "empty"):
                report.boards.append(_board(connector, result))
                break  # one board per ATS is enough; skip the other guesses
            if result.status == "failed":
                report.errors.append(f"{connector.source}/{token}: {result.error}")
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
        board_name=_board_name(jobs),
    )


def _board_name(jobs: list[Any]) -> str | None:
    """Return the company name shown on the board's jobs. Only Greenhouse includes one."""
    for job in jobs:
        if isinstance(job, dict) and job.get("company_name"):
            return job["company_name"]
    return None
