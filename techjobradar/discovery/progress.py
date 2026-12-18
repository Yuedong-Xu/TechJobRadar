"""Remember what discovery has probed, so a run can resume and later runs skip known seeds.

Each probe is one line of JSON in probed.jsonl in the discovery folder (data/discovery/ by
default), appended as soon as the probe ends, so a run that stops halfway loses at most the
seed it was on. A seed is probed again when:

- a request in its last probe failed;
- that probe is older than RECHECK_AFTER_DAYS: a board with no Canadian postings today may
  have some next month;
- it was probed by name before an ATS that names are tried on was added: such a probe
  never looked there. (Workable, added in Step 10, is found from links only, so seeds
  probed by name before it are complete.)

A probe in which a request failed changes no verdict: until the seed is probed again, its
last complete probe stands (load_last_complete). A failed check therefore drops no approved
board, the way a failed fetch closes no posting (CLAUDE.md hard rule 3).

(CLAUDE.md hard rule 9: after the bulk run, probe only new or changed seeds.)
"""

import dataclasses
import json
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from techjobradar.config import Seed
from techjobradar.discovery.probe import Board, SeedReport, guessed_ats
from techjobradar.discovery.sources import seed_board

PROBED_NAME = "probed.jsonl"
RECHECK_AFTER_DAYS = 30


def load_probed(path: Path, *, now: datetime) -> dict[str, SeedReport]:
    """Return the latest probe of each seed key that can be reused: complete and recent.

    Complete means no request failed, and a probe by name tried every ATS names are tried
    on now.
    """
    latest: dict[str, dict[str, Any]] = {}
    for key, record in _records(path):
        latest[key] = record  # a later line replaces an earlier one
    usable: dict[str, SeedReport] = {}
    for key, record in latest.items():
        probe = _read_probe(record)
        if probe is None:
            continue  # not a probe we can read: probe the seed again
        probed_at, report = probe
        if report.errors or now - probed_at > timedelta(days=RECHECK_AFTER_DAYS):
            continue
        if _missed_an_ats(report):
            continue
        usable[key] = report
    return usable


def load_last_complete(path: Path) -> dict[str, SeedReport]:
    """Return the latest probe of each seed key in which no request failed, however old.

    Discovery falls back on it when a request fails in this run's probe of a seed, so an
    approved board stays approved until a complete probe says otherwise.
    """
    complete: dict[str, SeedReport] = {}
    for key, record in _records(path):
        probe = _read_probe(record)
        if probe is not None and not probe[1].errors:
            complete[key] = probe[1]  # a later complete probe replaces an earlier one
    return complete


def _records(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    """Yield (key, record) for each line of the file that holds a probe's key, in file order."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
            key = record["key"]
        except (ValueError, KeyError, TypeError):
            continue  # a line cut short when a run stopped
        if isinstance(key, str):
            yield key, record


def _read_probe(record: dict[str, Any]) -> tuple[datetime, SeedReport] | None:
    """Return when a record's probe ran and what it found, or None if it can't be read."""
    try:
        probed_at = datetime.fromisoformat(record["probed_at"])
        report = SeedReport(
            Seed.model_validate(record["seed"]),
            boards=[Board(**board) for board in record["boards"]],
            tried=record["tried"],
            errors=record["errors"],
            note=record["note"],
        )
    except (ValueError, KeyError, TypeError):
        return None
    return probed_at, report


def _missed_an_ats(report: SeedReport) -> bool:
    """Return True if a probe by name didn't try every ATS names are tried on now.

    A seed that links to a board is checked on that board's ATS alone, and a probe with a note
    tried nothing on purpose (no token, or a system we don't fetch), so neither misses one.
    """
    if report.note is not None or seed_board(report.seed) is not None:
        return False
    tried = {attempt.split("/", 1)[0] for attempt in report.tried}  # "source/token"
    return not tried.issuperset(guessed_ats())


def save_probed(path: Path, key: str, report: SeedReport, *, probed_at: datetime) -> None:
    """Append one probe to the file, so it is kept even if the run stops later."""
    record = {
        "key": key,
        "probed_at": probed_at.isoformat(),
        "seed": report.seed.model_dump(mode="json"),
        "boards": [dataclasses.asdict(board) for board in report.boards],
        "tried": report.tried,
        "errors": report.errors,
        "note": report.note,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
