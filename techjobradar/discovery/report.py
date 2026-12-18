"""Turn discovery results into a candidates file, the auto watchlist, and lines to print.

Each board becomes one line of YAML that can be pasted into config/watchlist.yaml as it is.
The review hints go after a #, so YAML treats them as a comment.
"""

from datetime import datetime
from typing import Any

import yaml

from techjobradar.config import Problem
from techjobradar.discovery.approval import Candidate, Verdict
from techjobradar.discovery.probe import Board, SeedReport
from techjobradar.discovery.progress import RECHECK_AFTER_DAYS

HEADER = """\
# Discovery candidates from `make discover`, started {started}. Seeds checked: {count}.
#
# Where the seeds came from:
{sources}
#
# Every board found is in one of these sections (rules: config/discovery.yaml):
#   auto_approved    passed the rules: tracked through config/watchlist.auto.yaml.
#   needs_review     has postings in Canada, but its token was guessed from a company name,
#                    so it may belong to another company with that name. To track it, check
#                    it, then copy its line into config/watchlist.yaml under `companies:`.
#   no_canada_jobs   too few postings in Canada for now: not tracked, checked again after
#                    {recheck_days} days.
#   already_watched  in config/watchlist.yaml already.
#   ignored          under ignored_boards in config/discovery.yaml, with the reason there:
#                    never tracked automatically.
# The text after # helps you check a board: its jobs, how many are in Canada, example
# locations, and the company name it shows (Greenhouse and Workable only).
"""

AUTO_HEADER = """\
# Boards that passed the auto-approval rules in config/discovery.yaml, written by
# `make discover`. Don't edit this file: every run reads it back and writes it again, keeping
# each board while it still passes the rules, even once no seed source names it. To track
# another board, add it to config/watchlist.yaml; to stop tracking one, add it to
# ignored_boards in config/discovery.yaml. `make fetch` reads both watchlists.
"""

# The candidates file's board sections, in this order.
BOARD_SECTIONS: list[Verdict] = [
    "auto_approved",
    "needs_review",
    "no_canada_jobs",
    "already_watched",
    "ignored",
]


def candidates_text(
    reports: list[SeedReport],
    candidates: list[Candidate],
    problems: list[Problem],
    *,
    started: datetime,
    sources: list[str],
) -> str:
    """Return the candidates file: boards by verdict, seeds without one, anything to redo.

    sources has one line per seed source, such as "seeds.yaml: 107 seeds".
    """
    sections = [
        _section(verdict, _board_lines([c for c in candidates if c.verdict == verdict]))
        for verdict in BOARD_SECTIONS
    ]
    not_found = [
        _item({"name": r.seed.name, "group": r.seed.group, "reason": _reason(r)})
        for r in reports
        if not r.boards and not r.errors
    ]
    check_again = [
        _item({"name": r.seed.name, "group": r.seed.group, "errors": r.errors})
        for r in reports
        if r.errors
    ]
    skipped = [_item({"where": p.where, "reason": p.reason}) for p in problems]
    sections += [
        _section("not_found", not_found),
        _section("check_again", check_again),
        _section("skipped_seeds", skipped),
    ]

    header = HEADER.format(
        started=started.strftime("%Y-%m-%d %H:%M UTC"),
        count=len(reports),
        sources="\n".join(f"#   {line}" for line in sources),
        recheck_days=RECHECK_AFTER_DAYS,
    )
    return header + "\n" + "\n\n".join(sections) + "\n"


def auto_watchlist_text(candidates: list[Candidate]) -> str:
    """Return config/watchlist.auto.yaml: every auto-approved board, in the watchlist format.

    It has no date in it, so the same results always give the same file (hard rule 2).
    """
    lines = [
        _item({"name": c.seed.name, "source": c.board.source, "token": c.board.token})
        for c in candidates
        if c.verdict == "auto_approved"
    ]
    return AUTO_HEADER + "\n" + _section("companies", lines) + "\n"


def describe(report: SeedReport) -> str:
    """Return one line saying what discovery found for a seed, for the screen."""
    parts = []
    if report.boards:
        boards = [
            f"{b.source}/{b.token} ({b.jobs} jobs, {b.canada_jobs} in Canada)"
            for b in report.boards
        ]
        parts.append("found " + ", ".join(boards))
    if report.note:
        parts.append(report.note)
    if report.errors:
        parts.append("could not check " + ", ".join(report.errors))
    return f"{report.seed.name}: {' | '.join(parts) or 'no board'}"


def _board_lines(candidates: list[Candidate]) -> list[str]:
    """Return one pasteable line per board, under a comment naming its seed's group."""
    lines: list[str] = []
    group = None
    for candidate in candidates:
        if candidate.seed.group != group:
            group = candidate.seed.group
            lines.append(f"  # {group}")
        board = candidate.board
        entry = {"name": candidate.seed.name, "source": board.source, "token": board.token}
        lines.append(f"  - {_one_line(entry)}  # {_hints(board)}")
    return lines


def _reason(report: SeedReport) -> str:
    """Say why a seed has no board."""
    return report.note or "no board found; tried " + ", ".join(report.tried)


def _hints(board: Board) -> str:
    """Return the review hints for a board, as one line of text."""
    parts = [f"{board.jobs} jobs, {board.canada_jobs} in Canada"]
    if board.locations:
        parts.append("e.g. " + " | ".join(board.locations))
    if board.board_name:
        parts.append(f"board name: {board.board_name}")
    return "; ".join(parts).replace("\n", " ")


def _one_line(fields: dict[str, Any]) -> str:
    """Return a mapping as one line of YAML, such as {name: Acme, source: lever, token: acme}.

    PyYAML adds the quotes a value needs, for example around a name with an apostrophe.
    """
    text = yaml.safe_dump(
        fields, default_flow_style=True, sort_keys=False, allow_unicode=True, width=10_000
    )
    return text.strip()


def _item(fields: dict[str, Any]) -> str:
    """Return one list item of a section, indented under the section name."""
    return f"  - {_one_line(fields)}"


def _section(name: str, lines: list[str]) -> str:
    """Return a top-level YAML section; an empty one is written as an empty list."""
    if not lines:
        return f"{name}: []"
    return f"{name}:\n" + "\n".join(lines)
