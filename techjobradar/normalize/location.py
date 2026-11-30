"""Decide whether a job is in Canada, from the location fields each ATS gives.

Two steps, kept apart so each can be tested on its own:

1. job_place() reads a raw job the way its ATS stores locations (docs/sources.md) and returns
   a Place, which looks the same whatever the ATS.
2. is_in_canada() decides from a Place alone.

Discovery uses it to count a board's postings in Canada (config/discovery.yaml). Alerts and
the app can reuse it later.
"""

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Place:
    """Where a job is, as its ATS describes it: everything the Canada check looks at."""

    texts: tuple[str, ...]  # location names as written, e.g. "Toronto, ON" or "Remote - US"
    countries: tuple[str, ...]  # structured country fields: "CA" (Lever), "Canada" (Ashby)
    remote: bool | None  # True: remote; False: on-site or hybrid; None: the ATS doesn't say


NOWHERE = Place(texts=(), countries=(), remote=None)

# workplaceType values that say whether a job is remote. Ashby's isRemote is not used: it is
# true for hybrid jobs too (all 246 hybrid jobs in the Step 2 data).
_REMOTE = {"remote": True, "hybrid": False, "onsite": False, "on-site": False}


def job_place(source: str, job: Any) -> Place:
    """Read where a job is, the way its ATS stores it (docs/sources.md)."""
    if not isinstance(job, dict):
        return NOWHERE
    if source == "greenhouse":
        # offices[] can name places that location.name leaves out: 93 of 2,575 jobs in the
        # Step 2 data had a Canadian office that location.name didn't show.
        texts = [_get(job, "location", "name")]
        for office in _dicts(job.get("offices")):
            texts += [office.get("name"), office.get("location")]
        return Place(_strings(texts), countries=(), remote=None)
    if source == "lever":
        # country describes only the main location; allLocations lists them all.
        all_locations = _get(job, "categories", "allLocations")
        texts = all_locations if isinstance(all_locations, list) else []
        texts = texts or [_get(job, "categories", "location")]
        return Place(_strings(texts), _strings([job.get("country")]), _remote(job))
    if source == "ashby":
        places = [job, *_dicts(job.get("secondaryLocations"))]
        texts = [place.get("location") for place in places]
        countries = [_get(place, "address", "postalAddress", "addressCountry") for place in places]
        return Place(_strings(texts), _strings(countries), _remote(job))
    return NOWHERE


# Structured country values that mean Canada: the ISO 3166 alpha-2 and alpha-3 codes, and the
# name. Ashby writes names or codes ("Canada", "US"); Lever writes alpha-2 codes ("CA").
_CANADA_COUNTRIES = {"ca", "can", "canada"}

# Words that mean Canada in a location text. The cities are big enough, or unusual enough, to
# mean Canada on their own; other places count through a province code or the word Canada.
_CANADA_WORDS = re.compile(
    r"\b(canada|canadian"
    r"|ontario|quebec|québec|british columbia|alberta|manitoba|saskatchewan|nova scotia"
    r"|new brunswick|newfoundland|prince edward island|yukon|northwest territories|nunavut"
    r"|toronto|vancouver|montreal|montréal|ottawa|calgary|edmonton|waterloo|kitchener"
    r"|mississauga|markham|burnaby|winnipeg|saskatoon|regina)\b",
    re.IGNORECASE,
)

# A province code after a comma, as in "Oshawa, ON". Upper case only. PE, NL and SK are left
# out: they are also country codes (Peru, the Netherlands, Slovakia), as in "Amsterdam, NL".
_PROVINCE_CODE = re.compile(r",\s*(ON|BC|QC|AB|MB|NS|NB|YT|NT|NU)\b")

# Canada's alpha-3 code as a word, as in "Toronto, CAN". Upper case only.
_CAN = re.compile(r"\bCAN\b")

# Places outside Canada named like Canadian ones. They are removed before searching, so
# "Vancouver, WA; Toronto, ON" still counts because of Toronto. Add to this list when real
# data shows a new one.
_LOOKALIKES = re.compile(
    r"\b(vancouver,?\s*(wa|washington)|waterloo,?\s*(ia|iowa)|ontario,?\s*california"
    r"|new brunswick,?\s*(nj|new jersey))\b",
    re.IGNORECASE,
)


def is_canadian_country(value: str) -> bool:
    """Return True if a structured country value, such as Lever's "CA", means Canada."""
    return value.strip().casefold() in _CANADA_COUNTRIES


def mentions_canada(text: str) -> bool:
    """Return True if a location text names Canada, a province or a Canadian city."""
    text = _LOOKALIKES.sub("", text)
    return any(pattern.search(text) for pattern in (_CANADA_WORDS, _PROVINCE_CODE, _CAN))


def is_in_canada(place: Place) -> bool:
    """Return True if a job is in Canada, or is remote and open to people in Canada."""
    # Any one signal is enough: a job can list several places, and Lever's country describes
    # only the main one ("US" for a job in San Francisco and Toronto).
    if any(is_canadian_country(country) for country in place.countries):
        return True
    # Remote counts only when Canada is named ("Remote - Canada", or country CA). Plain
    # "Remote" usually means the company's home country. place.remote is for alerts (Step 5),
    # which can opt into remote jobs anywhere.
    return any(mentions_canada(text) for text in place.texts)


def _remote(job: dict[str, Any]) -> bool | None:
    """Return whether workplaceType says the job is remote; None if it's missing or unknown."""
    workplace = job.get("workplaceType")
    return _REMOTE.get(workplace.casefold()) if isinstance(workplace, str) else None


def _get(value: Any, *keys: str) -> Any:
    """Follow keys into nested dicts; return None as soon as one is missing."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _dicts(value: Any) -> list[dict[str, Any]]:
    """Return the dicts in a list; anything else, such as None, gives an empty list."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _strings(values: list[Any]) -> tuple[str, ...]:
    """Return the non-empty strings among values, stripped, in order."""
    return tuple(value.strip() for value in values if isinstance(value, str) and value.strip())
