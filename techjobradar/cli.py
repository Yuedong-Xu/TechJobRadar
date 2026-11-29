"""Command-line entry point. Run its commands through make, so .env is loaded.

`make discover` runs `python -m techjobradar.cli discover`.
"""

import argparse
import os
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from techjobradar.config import SEEDS_FILE, ConfigError, load_seeds
from techjobradar.connectors.http_client import make_client
from techjobradar.discovery.probe import SeedReport, Throttle, probe_seed
from techjobradar.discovery.report import candidates_text, describe

DISCOVERY_DIR = Path(__file__).resolve().parents[1] / "data" / "discovery"


def main(argv: list[str] | None = None) -> int:
    """Read the command line, run the command, and return its exit code."""
    parser = argparse.ArgumentParser(prog="techjobradar", description="TechJobRadar commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    discover = commands.add_parser(
        "discover", help="find the job boards of the companies in config/seeds.yaml"
    )
    discover.add_argument("--seeds", type=Path, default=SEEDS_FILE, help="seed file to read")
    discover.add_argument(
        "--out-dir", type=Path, default=DISCOVERY_DIR, help="folder for the candidates file"
    )
    args = parser.parse_args(argv)

    try:
        return run_discover(args.seeds, args.out_dir)
    except (ConfigError, RuntimeError) as error:
        # A missing file or setting: show the message, not a traceback.
        print(f"error: {error}", file=sys.stderr)
        return 2


def run_discover(
    seeds_path: Path,
    out_dir: Path,
    *,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Probe every seed, write the candidates file, and return 1 if any request failed."""
    seeds, problems = load_seeds(seeds_path)
    for problem in problems:
        print(f"skipped a seed ({problem.where}): {problem.reason}", file=sys.stderr)
    throttle = throttle or Throttle()
    started = datetime.now(UTC)

    reports: list[SeedReport] = []
    with make_client() as client:
        for number, seed in enumerate(seeds, start=1):
            report = probe_seed(seed, client, throttle, sleep=sleep)
            reports.append(report)
            print(f"[{number:>3}/{len(seeds)}] {describe(report)}", flush=True)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"candidates-{started:%Y%m%dT%H%M%SZ}.yaml"
    text = candidates_text(
        reports, problems, started=started, seeds_path=Path(os.path.relpath(seeds_path))
    )
    path.write_text(text, encoding="utf-8")

    with_board = sum(1 for report in reports if report.boards)
    boards = sum(len(report.boards) for report in reports)
    unchecked = sum(1 for report in reports if report.errors)
    print(
        f"\nDone. Companies with a board: {with_board} of {len(reports)}."
        f" Boards found: {boards}. Companies not fully checked: {unchecked}."
    )
    print(f"Review {os.path.relpath(path)}, then copy the boards you want into the watchlist.")
    return 1 if unchecked else 0


if __name__ == "__main__":
    sys.exit(main())
