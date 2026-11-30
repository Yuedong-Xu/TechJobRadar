"""Decide which open postings match the alert rules in config/alerts.yaml (PLAN.md §4).

A posting matches when all four hold:

1. its title contains one of the rules' roles, such as "software engineer";
2. its title contains one of the levels, such as "intern", if any levels are listed;
3. its title contains none of the excluded phrases, such as "senior";
4. one of the places switched on fits it, such as Ontario.

Matching happens here in Python rather than in SQL, so it is pure code that tests can call
without a database, and config/alerts.yaml is the only place the rules live.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Self

from techjobradar.config import AlertPlaces, AlertRules


@dataclass(frozen=True)
class OpenJob:
    """An open posting as alerts see it: a row of core.jobs with its company's name."""

    job_id: int
    company: str
    title: str
    location: str | None
    url: str | None
    posted_at: datetime | None
    # Where it is (normalize/location.py). None: not loaded since these columns were added.
    in_canada: bool | None
    in_ontario: bool | None
    remote: bool | None


def phrase_pattern(phrases: list[str]) -> re.Pattern[str] | None:
    """Return a pattern that finds any of the phrases as whole words, in any case.

    A phrase can't start or end inside a word: "intern" finds "Data Intern" but not
    "Internal Tools", and "lead" doesn't find "Leadership". Lookarounds are used instead of
    \\b, which fails next to punctuation: "sr." would never find "Sr. Engineer". Spaces in a
    phrase match the single spaces of a stored title. Returns None for an empty list.
    """
    if not phrases:
        return None
    alternatives = "|".join(re.escape(" ".join(phrase.split())) for phrase in phrases)
    return re.compile(rf"(?<!\w)(?:{alternatives})(?!\w)", re.IGNORECASE)


@dataclass(frozen=True)
class Matcher:
    """The alert rules, compiled once to test many postings."""

    roles: re.Pattern[str]
    levels: re.Pattern[str] | None  # None: every level
    exclude: re.Pattern[str] | None  # None: nothing excluded
    places: AlertPlaces

    @classmethod
    def from_rules(cls, rules: AlertRules) -> Self:
        """Compile the rules read from config/alerts.yaml."""
        roles = phrase_pattern(rules.roles)
        assert roles is not None  # AlertRules refuses an empty list of roles
        return cls(roles, phrase_pattern(rules.levels), phrase_pattern(rules.exclude), rules.places)

    def matches(self, job: OpenJob) -> bool:
        """Return True if both the posting's title and its place fit the rules."""
        return self.title_fits(job.title) and self.place_fits(job)

    def title_fits(self, title: str) -> bool:
        """Return True if the title names a role and a level, and nothing excluded."""
        if not self.roles.search(title):
            return False
        if self.levels and not self.levels.search(title):
            return False
        return not (self.exclude and self.exclude.search(title))

    def place_fits(self, job: OpenJob) -> bool:
        """Return True if any place switched on fits the posting.

        An unknown fact (None) never fits, so a posting not loaded since the location columns
        were added waits until a load sees it again.
        """
        places = self.places
        in_canada, remote = job.in_canada is True, job.remote is True
        return (
            (places.canada and in_canada)
            or (places.ontario and job.in_ontario is True)
            or (places.remote_canada and remote and in_canada)
            or (places.remote_anywhere and remote)
        )
