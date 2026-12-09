"""Decide where a job is (in Canada, in Ontario, remote) from the location fields each ATS gives.

Two steps, kept apart so each can be tested on its own:

1. job_place() reads a raw job the way its ATS stores locations (docs/sources.md) and returns
   a Place, which looks the same whatever the ATS.
2. is_in_canada(), is_in_ontario() and is_remote() decide from a Place alone. Each trusts a
   structured field first, such as Lever's country, and falls back to the location texts.

Discovery uses is_in_canada() to count a board's postings in Canada (config/discovery.yaml).
The loader stores all three answers in core.jobs, so alerts (and later the app) can filter on
them: the raw fields they come from are not stored.
"""

import re
from dataclasses import dataclass
from typing import Any

from techjobradar.normalize.fields import dicts, get_path, strings


@dataclass(frozen=True)
class Place:
    """Where a job is, as its ATS describes it: everything the location checks look at."""

    texts: tuple[str, ...]  # location names as written, e.g. "Toronto, ON" or "Remote - US"
    countries: tuple[str, ...]  # structured country fields: "CA" (Lever), "Canada" (Ashby)
    remote: bool | None  # True: remote; False: on-site or hybrid; None: the ATS doesn't say
    regions: tuple[str, ...] = ()  # structured province or state fields: "Ontario" (Ashby)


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
        texts = [get_path(job, "location", "name")]
        for office in dicts(job.get("offices")):
            texts += [office.get("name"), office.get("location")]
        return Place(strings(texts), countries=(), remote=None)
    if source == "lever":
        # country describes only the main location; allLocations lists them all.
        all_locations = get_path(job, "categories", "allLocations")
        texts = all_locations if isinstance(all_locations, list) else []
        texts = texts or [get_path(job, "categories", "location")]
        return Place(strings(texts), strings([job.get("country")]), _remote(job))
    if source == "ashby":
        places = [job, *dicts(job.get("secondaryLocations"))]
        texts = [place.get("location") for place in places]
        addresses = [get_path(place, "address", "postalAddress") for place in places]
        countries = [get_path(address, "addressCountry") for address in addresses]
        # Some jobs name Ontario only here: 66 Ashby jobs in Canada in the Step 4 data, such as
        # "Canada" (hybrid) with the region "Ontario".
        regions = [get_path(address, "addressRegion") for address in addresses]
        return Place(strings(texts), strings(countries), _remote(job), strings(regions))
    if source == "simplify":
        # locations[] are tidy texts such as "Toronto, ON, Canada" or "Remote in Canada";
        # there is no country or workplace field, so the texts decide everything.
        locations = job.get("locations")
        return Place(strings(locations if isinstance(locations, list) else []), (), None)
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
    # "Remote" usually means the company's home country. Alerts can still opt into remote
    # jobs anywhere, through is_remote().
    return any(mentions_canada(text) for text in place.texts)


# Words that mean Ontario in a location text: the province, and cities big enough, or unusual
# enough, to mean Ontario on their own. London and Hamilton are left out (England, New Zealand);
# they count through the province code, as in "London, ON".
_ONTARIO_WORDS = re.compile(
    r"\b(ontario|toronto|gta|greater toronto area|ottawa|waterloo|kitchener|mississauga"
    r"|markham|vaughan|oakville|richmond hill|brampton|guelph)\b",
    re.IGNORECASE,
)

# Ontario's code after a comma, as in "Oshawa, ON". Upper case only, as for _PROVINCE_CODE.
_ONTARIO_CODE = re.compile(r",\s*ON\b")

# Structured region values that mean Ontario: Ashby writes the name or the code.
_ONTARIO_REGIONS = {"on", "ontario"}

_REMOTE_WORD = re.compile(r"\bremote\b", re.IGNORECASE)


def mentions_ontario(text: str) -> bool:
    """Return True if a location text names Ontario or a city in it."""
    text = _LOOKALIKES.sub("", text)
    return any(pattern.search(text) for pattern in (_ONTARIO_WORDS, _ONTARIO_CODE))


def is_in_ontario(place: Place) -> bool:
    """Return True if a job names a place in Ontario, in a structured region or a location text."""
    # Any one signal is enough, as for Canada: a job can list several places.
    if any(region.casefold() in _ONTARIO_REGIONS for region in place.regions):
        return True
    return any(mentions_ontario(text) for text in place.texts)


def is_remote(place: Place) -> bool:
    """Return True if a job is remote.

    The ATS's workplace type decides when it gives one. Greenhouse never does, so then a
    location text that says "remote", such as "Remote - Canada", decides.
    """
    if place.remote is not None:
        return place.remote
    return any(_REMOTE_WORD.search(text) for text in place.texts)


def _remote(job: dict[str, Any]) -> bool | None:
    """Return whether workplaceType says the job is remote; None if it's missing or unknown."""
    workplace = job.get("workplaceType")
    return _REMOTE.get(workplace.casefold()) if isinstance(workplace, str) else None
