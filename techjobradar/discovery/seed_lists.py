"""Read job-board links from SimplifyJobs lists (docs/sources.md, "Seed sources for discovery").

A list holds postings, and each posting's link names the board it is on. boards_in_listings()
turns a list into the boards it names, once each. Links to systems we don't fetch, such as
Workday, are counted rather than dropped, so the discovery report can show how many there
are (PLAN: the Step 10 decision).
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from techjobradar.discovery.links import parse_board_link


@dataclass(frozen=True)
class ListedBoard:
    """A board that at least one posting in a list links to."""

    source: str  # "greenhouse", "lever" or "ashby"
    token: str  # spelled as in the first link to it
    company: str  # the company name most of its postings give; the token if none gives one
    postings: int  # how many postings in the list link to it, open or closed


@dataclass(frozen=True)
class ListContents:
    """Everything a list's links point to."""

    boards: list[ListedBoard]  # in the order the list first links to them
    unsupported: dict[str, int]  # links to systems we know but don't fetch: {"workday": 8251}
    other_links: int  # postings whose link names no system we know, or that have no link


@dataclass
class _Tally:
    """What the postings that link to one board have said so far."""

    token: str
    names: Counter[str] = field(default_factory=Counter)
    postings: int = 0


def boards_in_listings(listings: Any) -> ListContents:
    """Return the boards a SimplifyJobs list links to, once each, and what its other links are.

    Every posting counts, open or closed: a closed posting's link still names its board.
    Two links to one board count once, whatever the case of the token. Raises ValueError if
    listings is not a list, which would mean the file's format has changed.
    """
    if not isinstance(listings, list):
        raise ValueError(f"expected a list of postings, got {type(listings).__name__}")
    tallies: dict[tuple[str, str], _Tally] = {}  # (source, token in lower case) -> tally
    unsupported: Counter[str] = Counter()
    other_links = 0

    for posting in listings:
        url = posting.get("url") if isinstance(posting, dict) else None
        link = parse_board_link(url) if isinstance(url, str) else None
        if link is None:
            other_links += 1
            continue
        if link.token is None:  # a system we know but don't fetch, such as Workday
            unsupported[link.source] += 1
            continue
        key = (link.source, link.token.casefold())
        if key not in tallies:
            tallies[key] = _Tally(link.token)
        tally = tallies[key]
        tally.postings += 1
        company = posting.get("company_name")
        if isinstance(company, str) and company.strip():
            tally.names[company.strip()] += 1

    boards = [
        ListedBoard(source, tally.token, _company(tally), tally.postings)
        for (source, _), tally in tallies.items()
    ]
    return ListContents(boards, dict(unsupported), other_links)


def _company(tally: _Tally) -> str:
    """Return the name most postings give (on a tie, the first seen), or else the token."""
    return tally.names.most_common(1)[0][0] if tally.names else tally.token
