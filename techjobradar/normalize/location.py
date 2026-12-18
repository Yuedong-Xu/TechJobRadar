"""Decide where a job is (Canada, Ontario, the GTA, remote) from each ATS's location fields.

Two steps, kept apart so each can be tested on its own:

1. job_place() reads a raw job the way its ATS stores locations (docs/sources.md) and returns
   a Place, which looks the same whatever the ATS.
2. is_in_canada(), is_in_ontario(), is_in_gta() and is_remote() decide from a Place alone.
   Each trusts a structured field first, such as Lever's country, and falls back to the
   location texts.

Discovery uses is_in_canada() to count a board's postings in Canada (config/discovery.yaml).
The loader stores the answers in core.jobs, so alerts (and later the app) can filter on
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
    localities: tuple[str, ...] = ()  # structured city fields: "Toronto" (Ashby)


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
        localities = [get_path(address, "addressLocality") for address in addresses]
        return Place(
            strings(texts), strings(countries), _remote(job), strings(regions), strings(localities)
        )
    if source == "workable":
        # Each text is written from one place's city, region and country, such as "Toronto,
        # Ontario, Canada", so it keeps a city with its own region. regions and localities stay
        # empty: as flat lists they would let Ottawa's "Ontario" vouch for Burlington, Vermont
        # in a job listed in both. telecommuting says only whether the job is remote; false
        # covers on-site and hybrid, and both count as not remote, as hybrid does elsewhere.
        places = workable_places(job)
        countries = [place.get(key) for place in places for key in ("countryCode", "country")]
        telecommuting = job.get("telecommuting")
        return Place(
            strings([workable_place_text(place) for place in places]),
            strings(countries),
            telecommuting if isinstance(telecommuting, bool) else None,
        )
    if source == "simplify":
        # locations[] are tidy texts such as "Toronto, ON, Canada" or "Remote in Canada";
        # there is no country or workplace field, so the texts decide everything.
        locations = job.get("locations")
        return Place(strings(locations if isinstance(locations, list) else []), (), None)
    return NOWHERE


def workable_places(job: dict[str, Any]) -> list[dict[str, Any]]:
    """Return a Workable job's places: its locations[], or its top-level fields if that's empty.

    Workable lists a job once for each place; the connector joins those entries, so locations[]
    holds every place. city, state and country at the top describe only the first one.
    """
    places = dicts(job.get("locations"))
    if places:
        return places
    first = {"city": job.get("city"), "region": job.get("state"), "country": job.get("country")}
    return [first] if strings(list(first.values())) else []


def workable_place_text(place: dict[str, Any]) -> str:
    """Write a Workable place as its job page does, such as "Toronto, Ontario, Canada"."""
    return ", ".join(strings([place.get("city"), place.get("region"), place.get("country")]))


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
    # A place in the GTA is in Canada, even when the text doesn't say so: "Vaughan, On" (a
    # lower-case province code) and "2239 Sheppard Ave W, North York" were missed before.
    return any(mentions_canada(text) for text in place.texts) or is_in_gta(place)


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
    # A place in the GTA is in Ontario, so the areas nest: GTA within Ontario within Canada.
    return any(mentions_ontario(text) for text in place.texts) or is_in_gta(place)


# The Greater Toronto Area: the City of Toronto and the regions of Durham, York, Peel and Halton
# (decided 2026-12-18: Waterloo and Hamilton are not "near Toronto"; they count in Ontario).
#
# Names that mean the GTA on their own: no other well-known place has them.
_GTA_ALONE = re.compile(
    r"\b(toronto|gta|greater toronto area|mississauga|brampton|vaughan|scarborough|etobicoke"
    r"|north york|east york)\b",
    re.IGNORECASE,
)
# GTA towns whose names are also places elsewhere, mostly in the US: Burlington (Vermont),
# Milton and Concord (Massachusetts), Aurora (Illinois), Markham (Illinois), Richmond Hill
# (Georgia, and a street on Staten Island that real data had). They count only when the same
# text also says Ontario or Canada in so many words, as in "Oakville, ON" or "Markham, Ontario,
# Canada". mentions_ontario() won't do here: it counts Oakville and Markham themselves as
# Ontario, so a bare "Oakville" (Geotab lists its head office on US jobs) would vouch for itself.
_GTA_IF_CANADIAN = re.compile(
    r"\b(markham|richmond hill|oakville|burlington|milton|halton hills|georgetown|caledon"
    r"|pickering|ajax|whitby|oshawa|clarington|newmarket|aurora|king city|stouffville"
    r"|whitchurch-stouffville|east gwillimbury|concord|thornhill|woodbridge|maple)\b",
    re.IGNORECASE,
)
_SAYS_ONTARIO_OR_CANADA = re.compile(r"\b(ontario|canada)\b", re.IGNORECASE)


def mentions_gta(text: str) -> bool:
    """Return True if a location text names a place in the Greater Toronto Area.

    A name that is also a place elsewhere counts only when the same text names Ontario or
    Canada in so many words: "Burlington, ON" is in the GTA; "Burlington, VT" and a bare
    "Burlington" aren't.
    """
    text = _LOOKALIKES.sub("", text)
    if _GTA_ALONE.search(text):
        return True
    says_canadian = any(
        pattern.search(text) for pattern in (_SAYS_ONTARIO_OR_CANADA, _ONTARIO_CODE, _CAN)
    )
    return bool(_GTA_IF_CANADIAN.search(text)) and says_canadian


def is_in_gta(place: Place) -> bool:
    """Return True if a job names a place in the Greater Toronto Area.

    A structured city counts when the job's structured province is Ontario (Ashby writes both),
    so "Burlington" with region "Ontario" is in, and "Burlington" with region "VT" isn't.
    """
    in_ontario_region = any(region.casefold() in _ONTARIO_REGIONS for region in place.regions)
    for locality in place.localities:
        if _GTA_ALONE.fullmatch(locality.strip()) or (
            in_ontario_region and _GTA_IF_CANADIAN.fullmatch(locality.strip())
        ):
            return True
    return any(mentions_gta(text) for text in place.texts)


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
