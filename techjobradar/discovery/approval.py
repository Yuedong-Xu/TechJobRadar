"""Apply the auto-approval rules in config/discovery.yaml to the boards discovery found.

CLAUDE.md hard rule 9: a board is tracked automatically only if it passes every rule;
everything else waits for a person. Nothing is rejected here: a board without Canadian
postings is simply not tracked, and it is checked again later.
"""

from dataclasses import dataclass
from typing import Literal

from techjobradar.config import AutoApproveRules, Seed
from techjobradar.discovery.probe import Board, SeedReport
from techjobradar.discovery.sources import seed_board

# auto_approved: passes the rules, so it is tracked (config/watchlist.auto.yaml).
# needs_review: has postings in Canada, but its token was guessed from a company name.
# no_canada_jobs: fewer postings in Canada than the rules ask for; not tracked.
# already_watched: in config/watchlist.yaml already.
Verdict = Literal["auto_approved", "needs_review", "no_canada_jobs", "already_watched"]


@dataclass(frozen=True)
class Candidate:
    """A board discovery found, the seed that found it, and what happens next."""

    seed: Seed
    board: Board
    verdict: Verdict


def judge(
    reports: list[SeedReport], rules: AutoApproveRules, watched: set[tuple[str, str]]
) -> list[Candidate]:
    """Return one Candidate per board found, in the order the reports found them.

    A board can be found twice, for example by a guessed name and by a link. It counts as
    read from a link if any seed linked to it, and it keeps the first seed's name.
    """
    found: dict[tuple[str, str], tuple[Seed, Board]] = {}
    from_link: set[tuple[str, str]] = set()
    for report in reports:
        linked = seed_board(report.seed) is not None
        for board in report.boards:
            key = (board.source, board.token.casefold())
            found.setdefault(key, (report.seed, board))
            if linked:
                from_link.add(key)

    candidates = []
    for key, (seed, board) in found.items():
        if key in watched:
            verdict: Verdict = "already_watched"
        elif board.canada_jobs < rules.min_canada_postings:
            verdict = "no_canada_jobs"
        elif key in from_link or rules.allow_guessed_tokens:
            verdict = "auto_approved"
        else:
            verdict = "needs_review"
        candidates.append(Candidate(seed, board, verdict))
    return candidates
