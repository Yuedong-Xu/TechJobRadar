"""Turn discovery results into a candidates file to review, and one line per seed to print.

Each board found becomes one line of YAML that can be pasted into config/watchlist.yaml as
it is. The review hints go after a #, so YAML treats them as a comment.
"""

from datetime import datetime
from typing import Any

import yaml

from techjobradar.config import Problem
from techjobradar.discovery.probe import Board, SeedReport

HEADER = """\
# Discovery candidates from `make discover`, started {started}. Seeds checked: {count}.
#
# Where the seeds came from:
{sources}
#
# For each board you want to track, copy its line into config/watchlist.yaml under
# `companies:`. The text after # is there to help you decide: the number of jobs, roughly
# how many are in Canada, example locations, and the company name the board shows
# (Greenhouse only). A guessed board can belong to another company with the same name,
# so check before you copy.
"""


def candidates_text(
    reports: list[SeedReport], problems: list[Problem], *, started: datetime, sources: list[str]
) -> str:
    """Return the candidates file: found boards, seeds without one, and anything to redo.

    sources has one line per seed source, such as "seeds.yaml: 107 seeds".
    """
    found: list[str] = []
    group = None
    for report in reports:
        for board in report.boards:
            if report.seed.group != group:
                group = report.seed.group
                found.append(f"  # {group}")
            entry = {"name": report.seed.name, "source": board.source, "token": board.token}
            found.append(f"  - {_one_line(entry)}  # {_hints(board)}")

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

    header = HEADER.format(
        started=started.strftime("%Y-%m-%d %H:%M UTC"),
        count=len(reports),
        sources="\n".join(f"#   {line}" for line in sources),
    )
    sections = [
        _section("found", found),
        _section("not_found", not_found),
        _section("check_again", check_again),
        _section("skipped_seeds", skipped),
    ]
    return header + "\n" + "\n\n".join(sections) + "\n"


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
