"""Prove the auto-approval rules (config/discovery.yaml, hard rule 9) sort boards correctly."""

from techjobradar.config import AutoApproveRules, Seed
from techjobradar.discovery.approval import judge
from techjobradar.discovery.probe import Board, SeedReport

RULES = AutoApproveRules(min_canada_postings=1, allow_guessed_tokens=False)


def board(token: str, canada_jobs: int) -> Board:
    """An Ashby board with three jobs, canada_jobs of them in Canada."""
    return Board("ashby", token, jobs=3, canada_jobs=canada_jobs, locations=[], board_name=None)


def linked(token: str) -> Seed:
    """A seed that links to its board, so the token was read, not guessed."""
    url = f"https://jobs.ashbyhq.com/{token}"
    return Seed.model_validate({"group": "g", "name": token, "careers_url": url})


def named(name: str) -> Seed:
    """A name-only seed: its board was guessed."""
    return Seed(group="g", name=name)


def verdicts(
    reports: list[SeedReport],
    rules: AutoApproveRules = RULES,
    watched: frozenset[tuple[str, str]] = frozenset(),
    ignored: frozenset[tuple[str, str]] = frozenset(),
) -> list[tuple[str, str]]:
    """Return (token, verdict) for each board judge finds."""
    return [(c.board.token, c.verdict) for c in judge(reports, rules, set(watched), ignored)]


def test_each_board_gets_one_verdict() -> None:
    reports = [
        SeedReport(linked("readca"), boards=[board("readca", 2)]),
        SeedReport(named("Guessed"), boards=[board("guessed", 2)]),
        SeedReport(linked("nocanada"), boards=[board("nocanada", 0)]),
        SeedReport(named("Mine"), boards=[board("mine", 5)]),
    ]

    assert verdicts(reports, watched=frozenset({("ashby", "mine")})) == [
        ("readca", "auto_approved"),
        ("guessed", "needs_review"),
        ("nocanada", "no_canada_jobs"),
        ("mine", "already_watched"),
    ]


def test_a_guessed_board_that_a_link_also_names_is_approved_once() -> None:
    reports = [
        SeedReport(named("Cohere"), boards=[board("cohere", 3)]),
        SeedReport(linked("cohere"), boards=[board("cohere", 3)]),
    ]

    candidates = judge(reports, RULES, set())

    assert [(c.seed.name, c.verdict) for c in candidates] == [("Cohere", "auto_approved")]


def test_guessed_boards_are_approved_when_the_rules_allow_it() -> None:
    rules = AutoApproveRules(min_canada_postings=1, allow_guessed_tokens=True)
    reports = [SeedReport(named("Guessed"), boards=[board("guessed", 1)])]

    assert verdicts(reports, rules) == [("guessed", "auto_approved")]


def test_fewer_canadian_postings_than_the_rules_ask_for_are_not_enough() -> None:
    rules = AutoApproveRules(min_canada_postings=3, allow_guessed_tokens=False)
    reports = [SeedReport(linked("two"), boards=[board("two", 2)])]

    assert verdicts(reports, rules) == [("two", "no_canada_jobs")]


def test_an_ignored_board_is_never_approved() -> None:
    # It passes every rule: read from a link, with postings in Canada.
    reports = [SeedReport(linked("agency"), boards=[board("agency", 5)])]

    assert verdicts(reports, ignored=frozenset({("ashby", "agency")})) == [("agency", "ignored")]


def test_a_guessed_board_on_the_ignore_list_is_not_sent_to_review() -> None:
    # The board writes its token in capitals; the ignore list holds it in lower case.
    reports = [SeedReport(named("Agency"), boards=[board("Agency", 5)])]

    assert verdicts(reports, ignored=frozenset({("ashby", "agency")})) == [("Agency", "ignored")]


def test_the_watchlist_wins_over_the_ignore_list() -> None:
    # A board a person put in the watchlist is fetched either way, so say it is watched.
    reports = [SeedReport(linked("both"), boards=[board("both", 5)])]
    both = frozenset({("ashby", "both")})

    assert verdicts(reports, watched=both, ignored=both) == [("both", "already_watched")]
