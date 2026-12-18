"""Download the lists that seed discovery, and read job-board links from SimplifyJobs lists.

See docs/sources.md, "Seed sources for discovery".

- download_list() keeps the latest copy of a list in data/discovery/lists/, and downloads
  it again only if it changed (ETag and If-None-Match). If a download fails, the cached
  copy is used and marked stale: a failed download is not an empty list.
- boards_in_listings() turns a list into the boards its postings link to, once each. Links
  to systems we don't fetch, such as Workday, are counted rather than dropped, so the
  discovery report can show how many there are (PLAN: the Step 10 decision).
- seeds_from_yc_oss() turns the yc-oss list into name-only seeds for the companies in the
  wanted regions. yc-oss has no job links, so discovery guesses their boards.
- load_seed_links() reads config/seed_links.txt: job-board links pasted by hand, for example
  from a search such as site:jobs.ashbyhq.com Toronto.
"""

import gzip
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import ValidationError

from techjobradar.config import SEED_LINKS_FILE, Problem, Seed, SeedList
from techjobradar.connectors.http_client import get_with_retries
from techjobradar.discovery.links import board_url, parse_board_link

logger = logging.getLogger(__name__)

LISTS_DIR = Path(__file__).resolve().parents[2] / "data" / "discovery" / "lists"

# downloaded: a new copy came and was cached. unchanged: the server said 304, so the cached
# copy is current. stale: the download failed and the cached copy is used. failed: the
# download failed and there is no cached copy.
ListStatus = Literal["downloaded", "unchanged", "stale", "failed"]


@dataclass(frozen=True)
class ListDownload:
    """The copy of a list to use this run, and how it was obtained."""

    name: str
    status: ListStatus
    listings: list[Any] | None  # None only when status is "failed"
    downloaded_at: datetime | None  # when the copy in use was downloaded
    error: str | None  # why the download failed (stale or failed), else None


def download_list(
    client: httpx.Client,
    seed_list: SeedList,
    lists_dir: Path = LISTS_DIR,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> ListDownload:
    """Return the latest copy of a list, downloading it only if it changed since last time.

    Works for any SeedList from config/discovery.yaml (SimplifyJobs, yc-oss). The cached copy
    is saved as <lists_dir>/<name>.json.gz: an envelope with the URL, ETag and download time,
    plus the list exactly as it came, under "payload".
    """
    name = seed_list.name
    url = str(seed_list.url)
    path = lists_dir / f"{name}.json.gz"
    cached = _read_cache(path)
    etag = cached.get("etag") if cached else None
    headers = {"If-None-Match": etag} if isinstance(etag, str) else None

    try:
        response = get_with_retries(client, url, headers=headers, sleep=sleep)
    except httpx.HTTPError as error:  # the network kept failing, even after retries
        return _fall_back(name, cached, f"request failed: {type(error).__name__}: {error}")
    if response.status_code == 304 and cached is not None:
        return ListDownload(name, "unchanged", cached["payload"], _downloaded_at(cached), None)
    if response.status_code != 200:
        return _fall_back(name, cached, f"HTTP {response.status_code}")
    try:
        listings = response.json()
    except ValueError:
        return _fall_back(name, cached, "the response is not JSON")
    if not isinstance(listings, list):
        kind = type(listings).__name__
        return _fall_back(name, cached, f"expected a list of postings, got {kind}")

    downloaded_at = datetime.now(UTC)
    envelope = {
        "name": name,
        "url": url,
        "etag": response.headers.get("ETag"),
        "downloaded_at": downloaded_at.isoformat(),
        "payload": listings,
    }
    _write_cache(path, envelope)
    return ListDownload(name, "downloaded", listings, downloaded_at, None)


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


def seeds_from_simplify(contents: ListContents, group: str) -> list[Seed]:
    """Turn the boards a SimplifyJobs list links to into seeds that carry their board's link."""
    return [
        Seed(group=group, name=board.company, careers_url=board_url(board.source, board.token))
        for board in contents.boards
    ]


@dataclass(frozen=True)
class YcOssSeeds:
    """The seeds a yc-oss list gives, and how many companies it left out, by reason."""

    seeds: list[Seed]  # name-only, in list order
    other_regions: int  # companies tagged with none of the wanted regions
    unusable: int  # entries without a name, or that aren't a company at all


def seeds_from_yc_oss(companies: Any, regions: list[str], group: str = "yc-oss") -> YcOssSeeds:
    """Return a name-only seed for every company tagged with at least one of regions.

    Raises ValueError if companies is not a list, which would mean the format has changed.
    """
    if not isinstance(companies, list):
        raise ValueError(f"expected a list of companies, got {type(companies).__name__}")
    wanted = set(regions)
    seeds: list[Seed] = []
    other_regions = 0
    unusable = 0

    for company in companies:
        name = company.get("name") if isinstance(company, dict) else None
        if not isinstance(name, str) or not name.strip():
            unusable += 1
            continue
        tags = company.get("regions")
        tags = tags if isinstance(tags, list) else []
        if not any(isinstance(tag, str) and tag in wanted for tag in tags):
            other_regions += 1
            continue
        seeds.append(Seed(group=group, name=name))  # Seed strips the spaces around the name

    return YcOssSeeds(seeds, other_regions, unusable)


# Text after a space and "#" is a note. A "#" right after other text, as in
# https://example.com/careers#jobs, is part of the link.
_NOTE = re.compile(r"\s#")


def load_seed_links(path: Path = SEED_LINKS_FILE) -> tuple[list[Seed], list[Problem]]:
    """Return a seed for each job-board link in a links file, and a Problem for each other line.

    One link per line. Blank lines and lines starting with # are skipped, and text after
    " #" is a note. The file is optional: without it, there are no links.
    """
    if not path.exists():
        return [], []
    seeds: list[Seed] = []
    problems: list[Problem] = []
    first_line: dict[tuple[str, str], int] = {}  # (source, token in lower case) -> line number

    for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = _NOTE.split(text, maxsplit=1)[0].strip()
        if not line or line.startswith("#"):
            continue
        where = f"line {number}"
        link = parse_board_link(line)
        if link is None:
            problems.append(Problem(where, line, "not a link to a job board we know"))
            continue
        if link.token is None:  # a system we know but don't fetch, such as Workday
            reason = f"a link to {link.source}, which isn't supported yet"
            problems.append(Problem(where, line, reason))
            continue
        key = (link.source, link.token.casefold())
        if key in first_line:
            problems.append(Problem(where, line, f"same board as line {first_line[key]}"))
            continue
        url = line if "://" in line else f"https://{line}"
        try:
            seed = Seed(group="seed-links", name=link.token, careers_url=url)
        except ValidationError:  # rare: parse_board_link reads it, but it isn't a valid URL
            problems.append(Problem(where, line, "not a valid link"))
            continue
        first_line[key] = number
        seeds.append(seed)

    return seeds, problems


def _fall_back(name: str, cached: dict[str, Any] | None, error: str) -> ListDownload:
    """After a failed download, use the cached copy (stale) if there is one."""
    if cached is None:
        return ListDownload(name, "failed", None, None, error)
    return ListDownload(name, "stale", cached["payload"], _downloaded_at(cached), error)


def _read_cache(path: Path) -> dict[str, Any] | None:
    """Return the cached envelope, or None if there is none or it can't be read."""
    if not path.exists():
        return None
    try:
        envelope = json.loads(gzip.decompress(path.read_bytes()))
    except (OSError, EOFError, ValueError) as error:  # not gzip, cut short, or not JSON
        logger.warning("Ignoring the unreadable cache %s: %s", path, error)
        return None
    if not isinstance(envelope, dict) or not isinstance(envelope.get("payload"), list):
        logger.warning("Ignoring the cache %s: it holds no list", path)
        return None
    return envelope


def _write_cache(path: Path, envelope: dict[str, Any]) -> None:
    """Replace the cached copy in one step, so a crash never leaves half a file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_bytes(gzip.compress(json.dumps(envelope).encode("utf-8")))
    temporary.replace(path)  # a rename: readers see the old file or the new one, never half


def _downloaded_at(envelope: dict[str, Any]) -> datetime | None:
    """Return when a cached copy was downloaded, or None if the envelope doesn't say."""
    try:
        return datetime.fromisoformat(envelope["downloaded_at"])
    except (KeyError, TypeError, ValueError):
        return None
