"""Prove the alert rules match titles as whole words, and places as the switches say.

Pure tests: postings are built in memory, so no database is needed.
"""

import pytest

from techjobradar.alerts.rules import Matcher, OpenJob, phrase_pattern
from techjobradar.config import AlertPlaces, AlertRules

ALL_OFF = {"canada": False, "ontario": False, "remote_canada": False, "remote_anywhere": False}

# Where a posting is: (in_canada, in_ontario, remote). None: not known yet.
Where = tuple[bool | None, bool | None, bool | None]
TORONTO = (True, True, False)
VANCOUVER = (True, False, False)
REMOTE_CANADA = (True, False, True)
REMOTE_US = (False, False, True)
NEW_YORK = (False, False, False)


def posting(title: str = "Software Engineer Intern", where: Where = TORONTO) -> OpenJob:
    """An open posting with the given title, in the given place."""
    in_canada, in_ontario, remote = where
    return OpenJob(
        job_id=1,
        company="Acme",
        title=title,
        location=None,
        url=None,
        posted_at=None,
        in_canada=in_canada,
        in_ontario=in_ontario,
        remote=remote,
    )


def matcher(
    roles: list[str] | None = None,
    levels: list[str] | None = None,
    exclude: list[str] | None = None,
    **places: bool,
) -> Matcher:
    """Compile rules: one role unless told otherwise; only the places named are on (Ontario
    by default)."""
    switches = {**ALL_OFF, **(places or {"ontario": True})}
    rules = AlertRules(
        roles=roles or ["software engineer"],
        levels=levels or [],
        exclude=exclude or [],
        places=AlertPlaces(**switches),
    )
    return Matcher.from_rules(rules)


@pytest.mark.parametrize(
    ("phrase", "title", "expected"),
    [
        ("intern", "Data Engineering Intern", True),
        ("intern", "Intern - Software Engineer, Winter 2027", True),
        ("intern", "Internal Tools Developer", False),  # inside a longer word
        ("intern", "International Payments Engineer", False),
        ("lead", "Leadership Development Program", False),
        ("sr", "Sr. Data Engineer", True),
        ("co-op", "Software Developer Co-op (Winter 2027)", True),
        ("co-op", "Co-operative Banking Analyst", False),
        ("data engineer", "DATA ENGINEER", True),  # any case
        ("data engineer", "Data Engineering Intern", False),  # so list "data engineering" too
        ("ml engineer", "AI/ML Engineer Intern (2027)", True),  # a slash ends a word
        ("développeur", "Développeur logiciel", True),  # accented letters are letters
    ],
)
def test_phrases_match_whole_words_in_any_case(phrase: str, title: str, expected: bool) -> None:
    pattern = phrase_pattern([phrase])

    assert pattern is not None
    assert bool(pattern.search(title)) is expected


def test_no_phrases_give_no_pattern() -> None:
    assert phrase_pattern([]) is None


def test_extra_spaces_in_a_phrase_still_match() -> None:
    pattern = phrase_pattern(["data   engineer"])

    assert pattern is not None
    assert pattern.search("Data Engineer")  # titles are stored with single spaces


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Software Engineer Intern", True),
        ("Software Engineer, Co-op", True),
        ("Software Engineer", False),  # no level
        ("Marketing Intern", False),  # no role
        ("Senior Software Engineer Intern", False),  # excluded
        ("Software Engineer Co-op Lead", False),
    ],
)
def test_a_title_needs_a_role_a_level_and_nothing_excluded(title: str, expected: bool) -> None:
    rules = matcher(levels=["intern", "co-op"], exclude=["senior", "lead"])

    assert rules.title_fits(title) is expected


def test_no_levels_accept_every_level() -> None:
    rules = matcher(levels=[])

    assert rules.title_fits("Software Engineer")
    assert rules.title_fits("Software Engineer Intern")


@pytest.mark.parametrize(
    ("places", "where", "expected"),
    [
        ({"ontario": True}, TORONTO, True),
        ({"ontario": True}, VANCOUVER, False),
        ({"ontario": True}, REMOTE_CANADA, False),  # that needs remote_canada
        ({"remote_canada": True}, REMOTE_CANADA, True),
        ({"remote_canada": True}, REMOTE_US, False),
        ({"remote_anywhere": True}, REMOTE_US, True),
        ({"remote_anywhere": True}, TORONTO, False),
        ({"canada": True}, VANCOUVER, True),
        ({"canada": True}, NEW_YORK, False),
        ({"ontario": True, "remote_canada": True}, REMOTE_CANADA, True),  # any switch is enough
    ],
    ids=[
        "ontario_toronto",
        "ontario_vancouver",
        "ontario_remote_canada",
        "remote_canada",
        "remote_canada_remote_us",
        "remote_anywhere",
        "remote_anywhere_on_site",
        "canada_vancouver",
        "canada_new_york",
        "two_switches",
    ],
)
def test_a_place_fits_when_a_switch_that_is_on_fits(
    places: dict[str, bool], where: Where, expected: bool
) -> None:
    assert matcher(**places).place_fits(posting(where=where)) is expected


def test_an_unknown_place_never_fits() -> None:
    # Loaded before the location columns existed: it waits until a load sees it again.
    everything_on = matcher(canada=True, ontario=True, remote_canada=True, remote_anywhere=True)

    assert everything_on.place_fits(posting(where=(None, None, None))) is False


def test_the_rules_chosen_for_now_on_real_titles() -> None:
    # config/alerts.yaml on 2026-11-30, cut down: co-op and intern tech roles in Ontario or
    # remote for Canada. The titles are from the Step 4 data.
    rules = matcher(
        roles=["software engineer", "software engineering", "machine learning", "data engineer"],
        levels=["intern", "co-op"],
        exclude=["senior", "manager"],
        ontario=True,
        remote_canada=True,
    )

    assert rules.matches(posting("Software Engineering Intern 2027 (Toronto)", TORONTO))
    assert rules.matches(posting("Machine Learning Intern/Co-op (Winter 2027)", REMOTE_CANADA))
    assert not rules.matches(posting("Software Engineering Intern - Applications", VANCOUVER))
    assert not rules.matches(posting("Software Engineer Intern, Backend", REMOTE_US))
    assert not rules.matches(posting("Data Engineer", TORONTO))  # neither co-op nor intern
