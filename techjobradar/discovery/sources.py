"""Gather discovery's seeds from every source, merge them, and put them in probing order.

Sources, highest priority first (PLAN §1.1): config/seeds.yaml, config/seed_links.txt, the
SimplifyJobs lists, yc-oss, and last the boards approved by rule already
(config/watchlist.auto.yaml), so that each stays tracked while it passes the rules, even once
no other source names it. When several sources name the same board, or the same company for
name-only seeds, it is probed once, under the name and group of the highest source. Boards
already in the watchlist are not probed again.
"""

import dataclasses
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

import httpx

from techjobradar.config import (
    AUTO_WATCHLIST_NAME,
    DISCOVERY_FILE,
    SEED_LINKS_FILE,
    SEEDS_FILE,
    WATCHLIST_FILE,
    Problem,
    Seed,
    load_seeds,
    load_simplify_lists,
    load_watchlist,
    load_yc_oss,
)
from techjobradar.discovery.links import BOARD_URLS, board_url, parse_board_link
from techjobradar.discovery.seed_lists import (
    LISTS_DIR,
    ListDownload,
    boards_in_listings,
    download_list,
    load_seed_links,
    seeds_from_simplify,
    seeds_from_yc_oss,
)

SEEDS_SOURCE = "seeds.yaml"
LINKS_SOURCE = "seed_links.txt"
AUTO_SOURCE = AUTO_WATCHLIST_NAME  # the boards approved by rule already
AUTO_GROUP = "watchlist-auto"  # the group of a board that only this source names
AUTO_WATCHLIST_FILE = WATCHLIST_FILE.with_name(AUTO_WATCHLIST_NAME)


@dataclass(frozen=True)
class Gathered:
    """Every source's seeds, highest priority first, and a note on each source."""

    sourced: list[tuple[str, Seed]]  # (source, seed)
    problems: list[Problem]  # entries skipped in your own files, with the reason
    summary: list[str]  # one line per source, for the screen and the candidates file
    lists_ok: bool  # False if a list couldn't be downloaded this time (stale or failed)


def gather_seeds(
    client: httpx.Client,
    *,
    seeds_path: Path = SEEDS_FILE,
    seed_links_path: Path = SEED_LINKS_FILE,
    discovery_path: Path = DISCOVERY_FILE,
    lists_dir: Path = LISTS_DIR,
    auto_watchlist_path: Path = AUTO_WATCHLIST_FILE,
    sleep: Callable[[float], None] = time.sleep,
) -> Gathered:
    """Read your two seed files, download the lists, then read the boards approved by rule
    already, in priority order."""
    sourced: list[tuple[str, Seed]] = []
    problems: list[Problem] = []
    summary: list[str] = []
    downloads: list[ListDownload] = []

    seeds, seed_problems = load_seeds(seeds_path)
    sourced += [(SEEDS_SOURCE, seed) for seed in seeds]
    problems += [_in_file(SEEDS_SOURCE, problem) for problem in seed_problems]
    summary.append(f"{SEEDS_SOURCE}: {len(seeds)} seeds{_skipped(seed_problems)}")

    if seed_links_path.exists():
        links, link_problems = load_seed_links(seed_links_path)
        sourced += [(LINKS_SOURCE, seed) for seed in links]
        problems += [_in_file(LINKS_SOURCE, problem) for problem in link_problems]
        summary.append(f"{LINKS_SOURCE}: {len(links)} links{_skipped(link_problems)}")
    else:
        summary.append(f"{LINKS_SOURCE}: no such file, so no links")

    for simplify_list in load_simplify_lists(discovery_path):
        download = download_list(client, simplify_list, lists_dir, sleep=sleep)
        downloads.append(download)
        if download.listings is None:
            summary.append(_how_obtained(download))
            continue
        contents = boards_in_listings(download.listings)
        sourced += [(download.name, seed) for seed in seeds_from_simplify(contents, download.name)]
        by_count = sorted(contents.unsupported.items(), key=lambda item: -item[1])
        others = ", ".join(f"{system} {count}" for system, count in by_count) or "none"
        summary.append(
            f"{_how_obtained(download)}: {len(contents.boards)} boards;"
            f" links to systems we don't fetch: {others}"
        )

    yc_oss = load_yc_oss(discovery_path)
    download = download_list(client, yc_oss, lists_dir, sleep=sleep)
    downloads.append(download)
    if download.listings is None:
        summary.append(_how_obtained(download))
    else:
        found = seeds_from_yc_oss(download.listings, yc_oss.regions, group=download.name)
        sourced += [(download.name, seed) for seed in found.seeds]
        regions = ", ".join(yc_oss.regions)
        summary.append(
            f"{_how_obtained(download)}: {len(found.seeds)} companies in {regions},"
            f" of {len(download.listings)}"
        )

    # Last, the boards approved by rule already: each is judged again on every run, so it stays
    # tracked while it passes the rules, even once no source above names it. SimplifyJobs
    # removes companies from its lists, and six approved boards dropped silently that way
    # (DEVLOG 2026-12-18).
    if auto_watchlist_path.exists():
        tracked = _tracked_seeds(auto_watchlist_path)
        sourced += [(AUTO_SOURCE, seed) for seed in tracked]
        summary.append(f"{AUTO_SOURCE}: {len(tracked)} boards tracked by rule")
    else:
        summary.append(f"{AUTO_SOURCE}: no such file, so no boards tracked by rule yet")

    lists_ok = all(d.status in ("downloaded", "unchanged") for d in downloads)
    return Gathered(sourced, problems, summary, lists_ok)


def _tracked_seeds(path: Path) -> list[Seed]:
    """Return a seed for each board in the auto watchlist, linking to the board itself.

    The link gives the seed the board's key, so the board's earlier probes are reused.
    """
    boards, _ = load_watchlist(path)  # `make fetch` reports the file's own problems
    return [
        Seed(group=AUTO_GROUP, name=board.name, careers_url=board_url(board.source, board.token))
        for board in boards
        if board.source in BOARD_URLS  # discovery approves boards on the ATSs only
    ]


@dataclass
class MergedSeed:
    """One seed to probe, and every source that named it, highest priority first."""

    seed: Seed
    sources: list[str]


@dataclass(frozen=True)
class Merge:
    """The seeds to probe, in probing order, and those left out because they are watched."""

    to_probe: list[MergedSeed]
    watched: list[MergedSeed]


def merge_seeds(sourced: list[tuple[str, Seed]], watched: set[tuple[str, str]]) -> Merge:
    """Merge the seeds that name the same board or company, and order them for probing.

    sourced is in priority order, so the first source to name something gives its name and
    group. watched holds (source, token in lower case) for every board already watched.
    """
    merged: dict[str, MergedSeed] = {}
    for source, seed in sourced:
        key = seed_key(seed)
        if key in merged:
            merged[key].sources.append(source)
        else:
            merged[key] = MergedSeed(seed, [source])

    to_probe = [m for m in merged.values() if seed_board(m.seed) not in watched]
    left_out = [m for m in merged.values() if seed_board(m.seed) in watched]
    return Merge(_probe_order(to_probe), left_out)


def seed_key(seed: Seed) -> str:
    """Return what identifies a seed across sources and runs: its board, or else its name."""
    board = seed_board(seed)
    return f"board:{board[0]}:{board[1]}" if board else f"name:{seed.name.casefold()}"


def seed_board(seed: Seed) -> tuple[str, str] | None:
    """Return (source, token in lower case) if the seed links to a supported board."""
    link = parse_board_link(str(seed.careers_url)) if seed.careers_url else None
    if link is None or link.token is None:
        return None
    return (link.source, link.token.casefold())


def _probe_order(seeds: list[MergedSeed]) -> list[MergedSeed]:
    """Your own seeds first; then boards, taking turns by ATS; then other name-only seeds.

    Requests to one ATS are spaced out (Throttle), so letting the ATSs take turns means the
    next request rarely has to wait.
    """
    yours: list[MergedSeed] = []
    by_ats: dict[str, list[MergedSeed]] = {}
    names_only: list[MergedSeed] = []
    for merged in seeds:
        board = seed_board(merged.seed)
        if merged.sources[0] == SEEDS_SOURCE:
            yours.append(merged)
        elif board is None:
            names_only.append(merged)
        else:
            by_ats.setdefault(board[0], []).append(merged)
    # zip_longest pairs the first board of each ATS, then the second of each, and so on.
    turns = [m for row in zip_longest(*by_ats.values()) for m in row if m is not None]
    return yours + turns + names_only


def _how_obtained(download: ListDownload) -> str:
    """Say how a list was obtained, such as "simplify-intern (unchanged since 2026-11-29)"."""
    day = f"{download.downloaded_at:%Y-%m-%d}" if download.downloaded_at else "an unknown day"
    if download.status == "downloaded":
        return f"{download.name} (downloaded)"
    if download.status == "unchanged":
        return f"{download.name} (unchanged since {day})"
    if download.status == "stale":
        return f"{download.name} (download failed: {download.error}; using the copy from {day})"
    return f"{download.name} (download failed: {download.error}; no copy to use)"


def _in_file(file: str, problem: Problem) -> Problem:
    """Say which file a skipped entry is in, as in "seed_links.txt, line 7"."""
    return dataclasses.replace(problem, where=f"{file}, {problem.where}")


def _skipped(problems: list[Problem]) -> str:
    """Return a note on skipped entries, or nothing if there are none."""
    return f" ({len(problems)} skipped, listed in the candidates file)" if problems else ""
