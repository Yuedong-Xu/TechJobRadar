"""Command-line entry point. Run its commands through make, so .env is loaded.

`make discover` runs `python -m techjobradar.cli discover`, and `make fetch` runs
`python -m techjobradar.cli fetch`.
"""

import argparse
import dataclasses
import logging
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx

from techjobradar.config import (
    DISCOVERY_FILE,
    SEED_LINKS_FILE,
    SEEDS_FILE,
    WATCHLIST_FILE,
    ConfigError,
    WatchedBoard,
    load_watchlist,
)
from techjobradar.connectors import CONNECTORS
from techjobradar.connectors.base import FetchResult
from techjobradar.connectors.http_client import make_client
from techjobradar.connectors.landing import RAW_DIR, land
from techjobradar.discovery.probe import SeedReport, Throttle, probe_seed
from techjobradar.discovery.report import candidates_text, describe
from techjobradar.discovery.seed_lists import LISTS_DIR
from techjobradar.discovery.sources import Gathered, Merge, gather_seeds, merge_seeds
from techjobradar.ops.logs import json_logging, log_context
from techjobradar.ops.runs import new_run_id

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DISCOVERY_DIR = DATA_DIR / "discovery"
LOG_DIR = DATA_DIR / "logs"

# Statuses that mean a watched board needs a person to look at it.
NEEDS_A_LOOK = ("failed", "not_found")

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    """Read the command line, run the command, and return its exit code."""
    parser = argparse.ArgumentParser(prog="techjobradar", description="TechJobRadar commands.")
    commands = parser.add_subparsers(dest="command", required=True)

    discover = commands.add_parser(
        "discover", help="find job boards from every seed source (see config/discovery.yaml)"
    )
    discover.add_argument("--seeds", type=Path, default=SEEDS_FILE, help="seed file to read")
    discover.add_argument(
        "--out-dir", type=Path, default=DISCOVERY_DIR, help="folder for the candidates file"
    )

    fetch = commands.add_parser("fetch", help="fetch every board in config/watchlist.yaml once")
    fetch.add_argument("--watchlist", type=Path, default=WATCHLIST_FILE, help="watchlist to read")
    fetch.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="folder for raw responses")
    fetch.add_argument("--log-dir", type=Path, default=LOG_DIR, help="folder for the JSON log")

    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            return run_fetch(args.watchlist, args.raw_dir, args.log_dir)
        return run_discover(args.seeds, args.out_dir)
    except (ConfigError, RuntimeError) as error:
        # A missing file or setting: show the message, not a traceback.
        print(f"error: {error}", file=sys.stderr)
        return 2


def run_discover(
    seeds_path: Path,
    out_dir: Path,
    *,
    seed_links_path: Path = SEED_LINKS_FILE,
    discovery_path: Path = DISCOVERY_FILE,
    watchlist_path: Path = WATCHLIST_FILE,
    lists_dir: Path = LISTS_DIR,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Gather seeds from every source, probe them, and write the candidates file.

    Returns 1 if any request failed or a list couldn't be downloaded this time, so a
    scheduler can raise an alarm. The candidates file is written either way.
    """
    throttle = throttle or Throttle()
    started = datetime.now(UTC)

    with make_client() as client:
        gathered = gather_seeds(
            client,
            seeds_path=seeds_path,
            seed_links_path=seed_links_path,
            discovery_path=discovery_path,
            lists_dir=lists_dir,
            sleep=sleep,
        )
        for problem in gathered.problems:
            print(f"skipped ({problem.where}): {problem.reason}", file=sys.stderr)
        merge = merge_seeds(gathered.sourced, _watched_boards(watchlist_path))
        summary = [*gathered.summary, _merge_note(gathered, merge)]
        print("Seeds:\n" + "\n".join(f"  {line}" for line in summary), flush=True)

        reports: list[SeedReport] = []
        total = len(merge.to_probe)
        width = len(str(total))
        for number, merged in enumerate(merge.to_probe, start=1):
            report = probe_seed(merged.seed, client, throttle, sleep=sleep)
            reports.append(report)
            print(f"[{number:>{width}}/{total}] {describe(report)}", flush=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"candidates-{started:%Y%m%dT%H%M%SZ}.yaml"
    text = candidates_text(reports, gathered.problems, started=started, sources=summary)
    path.write_text(text, encoding="utf-8")

    with_board = sum(1 for report in reports if report.boards)
    boards = sum(len(report.boards) for report in reports)
    unchecked = sum(1 for report in reports if report.errors)
    print(
        f"\nDone. Seeds with a board: {with_board} of {len(reports)}."
        f" Boards found: {boards}. Seeds not fully checked: {unchecked}."
    )
    if not gathered.lists_ok:
        print("A list couldn't be downloaded this time; see Seeds above.")
    print(f"Review {os.path.relpath(path)}, then copy the boards you want into the watchlist.")
    return 1 if unchecked or not gathered.lists_ok else 0


def _watched_boards(path: Path) -> set[tuple[str, str]]:
    """Return (source, token in lower case) for every board in the watchlist, if there is one."""
    if not path.exists():
        return set()
    boards, _ = load_watchlist(path)  # `make fetch` reports the watchlist's own problems
    return {(board.source, board.token.casefold()) for board in boards}


def _merge_note(gathered: Gathered, merge: Merge) -> str:
    """Say what merging did, for the summary."""
    duplicates = len(gathered.sourced) - len(merge.to_probe) - len(merge.watched)
    return (
        f"after merging: {len(merge.to_probe)} to probe; {duplicates} merged as duplicates;"
        f" {len(merge.watched)} already watched"
    )


def run_fetch(
    watchlist_path: Path,
    raw_dir: Path,
    log_dir: Path,
    *,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Fetch every watched board once, save the raw responses, and return 1 if any needs a look.

    A board needs a look when its fetch failed or the board no longer exists.
    """
    boards, problems = load_watchlist(watchlist_path)
    for problem in problems:
        print(f"skipped a watchlist entry ({problem.where}): {problem.reason}", file=sys.stderr)
    throttle = throttle or Throttle()
    run_id = new_run_id()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"fetch-{run_id}.jsonl"

    results: list[tuple[WatchedBoard, FetchResult]] = []
    # make_client comes first: without a contact email it fails before any file is created.
    with (
        make_client() as client,
        log_path.open("w", encoding="utf-8") as log_file,
        json_logging(run_id, log_file),
    ):
        logger.info("fetch started", extra={"boards": len(boards)})
        for number, board in enumerate(boards, start=1):
            with log_context(source=board.source, company=board.name):
                result = _fetch_and_land(board, client, throttle, run_id, raw_dir, sleep)
            results.append((board, result))
            print(f"[{number:>3}/{len(boards)}] {board.name}: {_outcome(result)}", flush=True)
        logger.info("fetch finished", extra=_counts(results))

    print("\n" + _summary_table(results))
    attention = [(board, result) for board, result in results if result.status in NEEDS_A_LOOK]
    for board, result in attention:
        print(f"Needs a look: {board.name} ({board.source}/{board.token}): {_outcome(result)}")
    jobs = sum(result.job_count or 0 for _, result in results)
    print(
        f"\nDone. Boards fetched: {len(results)}. Jobs: {jobs}. Needing a look: {len(attention)}."
    )
    print(f"Raw files: {os.path.relpath(raw_dir)}/  JSON log: {os.path.relpath(log_path)}")
    return 1 if attention else 0


def _fetch_and_land(
    board: WatchedBoard,
    client: httpx.Client,
    throttle: Throttle,
    run_id: str,
    raw_dir: Path,
    sleep: Callable[[float], None],
) -> FetchResult:
    """Fetch one board and save the raw response; return the result without its payload.

    Anything unexpected, such as a bug or a full disk, is logged and becomes a failed
    result, so one board can't stop the run.
    """
    connector = CONNECTORS[board.source]
    try:
        throttle.wait(board.source)
        result = connector.fetch(client, board.token, sleep=sleep)
        raw_file = land(result, run_id, board.name, raw_dir)
    except Exception as error:
        logger.exception("could not fetch or save this board")
        return FetchResult(
            source=board.source,
            token=board.token,
            url=connector.list_url(board.token),
            status="failed",
            http_status=None,
            job_count=None,
            payload=None,
            error=f"{type(error).__name__}: {error}",
            fetched_at=datetime.now(UTC),
        )
    logger.info(
        "fetched",
        extra={
            "status": result.status,
            "http_status": result.http_status,
            "jobs": result.job_count,
            "error": result.error,
            "raw_file": raw_file,
        },
    )
    return dataclasses.replace(result, payload=None)  # it's saved now; free the memory


def _outcome(result: FetchResult) -> str:
    """Say in a few words how one board's fetch went."""
    if result.status in ("success", "empty"):
        return f"{result.status}, {result.job_count} jobs"
    return f"{result.status} ({result.error})"


def _counts(results: list[tuple[WatchedBoard, FetchResult]]) -> dict[str, int]:
    """Count the boards per status, and all the jobs found, for the run's last log line."""
    counts = dict.fromkeys(("success", "empty", "not_found", "failed"), 0)
    for _, result in results:
        counts[result.status] += 1
    counts["jobs"] = sum(result.job_count or 0 for _, result in results)
    return counts


def _summary_table(results: list[tuple[WatchedBoard, FetchResult]]) -> str:
    """Return a text table with one row per board: company, source, status, HTTP, jobs."""
    width = max([len("company"), *(len(board.name) for board, _ in results)])
    lines = [f"{'company':<{width}}  {'source':<10}  {'status':<9}  {'http':>4}  {'jobs':>5}"]
    for board, result in results:
        http = "-" if result.http_status is None else result.http_status
        jobs = "-" if result.job_count is None else result.job_count
        lines.append(
            f"{board.name:<{width}}  {board.source:<10}  {result.status:<9}  {http:>4}  {jobs:>5}"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
