"""Prove the Canada check reads each ATS's location fields and decides as documented.

The jobs below are cut down from real responses (docs/sources.md): only the fields that
job_place() reads are kept.
"""

import pytest

from techjobradar.normalize.location import (
    NOWHERE,
    Place,
    is_canadian_country,
    is_in_canada,
    is_in_gta,
    is_in_ontario,
    is_remote,
    job_place,
    mentions_canada,
    mentions_gta,
    mentions_ontario,
)


def test_greenhouse_reads_the_location_and_every_office() -> None:
    # location.name shows one place; only the office shows the job is also in Toronto.
    job = {
        "location": {"name": "Remote UK"},
        "offices": [{"name": "Toronto", "location": "Toronto, Ontario, Canada"}],
    }

    assert job_place("greenhouse", job) == Place(
        texts=("Remote UK", "Toronto", "Toronto, Ontario, Canada"), countries=(), remote=None
    )


def test_lever_reads_all_locations_and_the_main_country() -> None:
    job = {
        "categories": {
            "location": "San Francisco, CA",
            "allLocations": ["San Francisco, CA", "Toronto, ON"],
        },
        "country": "US",
        "workplaceType": "hybrid",
    }

    assert job_place("lever", job) == Place(
        texts=("San Francisco, CA", "Toronto, ON"), countries=("US",), remote=False
    )


def test_lever_without_all_locations_uses_location() -> None:
    job = {"categories": {"location": "Remote"}, "country": "CA", "workplaceType": "remote"}

    assert job_place("lever", job) == Place(texts=("Remote",), countries=("CA",), remote=True)


def test_ashby_reads_every_address_and_ignores_is_remote() -> None:
    # isRemote is true for hybrid jobs too, so workplaceType decides.
    job = {
        "location": "All Benevity-ite Locations",
        "address": {"postalAddress": {"addressCountry": "Canada"}},
        "secondaryLocations": [
            {
                "location": "London",
                "address": {"postalAddress": {"addressCountry": "United Kingdom"}},
            }
        ],
        "isRemote": True,
        "workplaceType": "Hybrid",
    }

    assert job_place("ashby", job) == Place(
        texts=("All Benevity-ite Locations", "London"),
        countries=("Canada", "United Kingdom"),
        remote=False,
    )


def test_ashby_reads_the_region_of_every_address() -> None:
    # The text says only "Canada"; the address says which province.
    job = {
        "location": "Canada",
        "address": {"postalAddress": {"addressCountry": "Canada", "addressRegion": "Ontario"}},
        "secondaryLocations": [{"location": "Remote", "address": {"postalAddress": {}}}],
        "workplaceType": "Hybrid",
    }

    assert job_place("ashby", job) == Place(
        texts=("Canada", "Remote"), countries=("Canada",), remote=False, regions=("Ontario",)
    )


def test_workable_reads_every_place() -> None:
    # The connector has joined the entries Workable lists once for each place.
    job = {
        "city": "Boston",  # the top-level fields describe only the first place
        "state": "Massachusetts",
        "country": "United States",
        "telecommuting": True,
        "locations": [
            {"country": "United States", "countryCode": "US", "city": "Boston",
             "region": "Massachusetts", "hidden": False},
            {"country": "Canada", "countryCode": "CA", "city": "Toronto", "region": "Ontario",
             "hidden": False},
        ],
    }  # fmt: skip

    assert job_place("workable", job) == Place(
        texts=("Boston, Massachusetts, United States", "Toronto, Ontario, Canada"),
        countries=("US", "United States", "CA", "Canada"),
        remote=True,
    )


def test_workable_without_locations_uses_the_top_level_fields() -> None:
    job = {"city": "Montreal", "state": "Quebec", "country": "Canada", "telecommuting": False}

    assert job_place("workable", job) == Place(
        texts=("Montreal, Quebec, Canada",), countries=("Canada",), remote=False
    )


@pytest.mark.parametrize(
    ("places", "expected"),
    [
        ([("Toronto", "Ontario", "Canada")], (True, True, True)),
        ([("Markham", "Ontario", "Canada")], (True, True, True)),  # also a town in Illinois
        ([("Ottawa", "Ontario", "Canada")], (True, True, False)),
        ([("London", "England", "United Kingdom")], (False, False, False)),
        # Ottawa's region must not vouch for Burlington, Vermont.
        ([("Burlington", "Vermont", "United States"), ("Ottawa", "Ontario", "Canada")],
         (True, True, False)),
    ],
    ids=["toronto", "markham", "ottawa", "london_england", "burlington_vermont_and_ottawa"],
)  # fmt: skip
def test_a_workable_city_counts_with_its_own_region(
    places: list[tuple[str, str, str]], expected: tuple[bool, bool, bool]
) -> None:
    job = {
        "locations": [
            {"city": city, "region": region, "country": country} for city, region, country in places
        ]
    }

    place = job_place("workable", job)

    assert (is_in_canada(place), is_in_ontario(place), is_in_gta(place)) == expected


def test_simplify_reads_every_location_text() -> None:
    job = {"locations": ["Remote in Canada", "Vancouver, BC, Canada"]}

    assert job_place("simplify", job) == Place(
        texts=("Remote in Canada", "Vancouver, BC, Canada"), countries=(), remote=None
    )


@pytest.mark.parametrize(
    ("source", "job"),
    [
        ("greenhouse", None),
        ("lever", "not a job"),
        ("ashby", {"address": [], "secondaryLocations": "oops", "workplaceType": "Unknown"}),
        ("simplify", {"locations": "Toronto, ON, Canada"}),  # text, not a list
        ("workable", {"locations": "Toronto", "city": 7, "telecommuting": "yes"}),
        ("workday", {"location": "Toronto, ON"}),
    ],
    ids=[
        "none",
        "a_string",
        "fields_of_the_wrong_shape",
        "locations_not_a_list",
        "workable_fields_of_the_wrong_shape",
        "unknown_source",
    ],
)
def test_broken_or_unknown_jobs_are_nowhere(source: str, job: object) -> None:
    assert job_place(source, job) == NOWHERE


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Toronto, ON", True),
        ("Oshawa, ON", True),  # a province code is enough
        ("Winnipeg", True),
        ("KOHO (CAN)", True),
        ("Montréal, QC", True),
        ("Remote (United States | Canada)", True),
        ("Vancouver, WA; Toronto, ON", True),  # the look-alike goes, Toronto stays
        ("Toronto, CA", True),
        ("New York, NY", False),
        ("Remote US", False),
        ("Remote", False),
        ("North America", False),
        ("Amsterdam, NL", False),  # NL is the Netherlands here, not Newfoundland
        ("Vancouver, WA", False),
        ("Waterloo, Iowa", False),
        ("New Brunswick, NJ", False),
        ("Ontario, California", False),
        ("SCANDINAVIA", False),  # CAN inside a word doesn't count
    ],
)
def test_mentions_canada(text: str, expected: bool) -> None:
    assert mentions_canada(text) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("CA", True),
        ("can", True),
        (" Canada ", True),
        ("US", False),
        ("United States", False),
        ("", False),
    ],
)
def test_is_canadian_country(value: str, expected: bool) -> None:
    assert is_canadian_country(value) is expected


# Cases every reasonable rule agrees on. Two judgement calls (a US country next to a Canadian
# place; remote with no country at all) get their own tests once they are decided.
@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (Place(texts=("Toronto, ON",), countries=(), remote=None), True),
        (Place(texts=("All Benevity-ite Locations",), countries=("Canada",), remote=None), True),
        (Place(texts=("New York, NY",), countries=("US",), remote=False), False),
        (Place(texts=("Remote US",), countries=("US",), remote=True), False),
        (NOWHERE, False),
    ],
    ids=["text_says_canada", "country_says_canada", "us_on_site", "us_remote", "no_information"],
)
def test_is_in_canada_clear_cases(place: Place, expected: bool) -> None:
    assert is_in_canada(place) is expected


def test_a_canadian_place_counts_even_next_to_a_us_country() -> None:
    # Decided 2026-11-29: any one signal is enough. Lever's country describes only the main
    # location; 24 Lever jobs in the Step 2 data listed Toronto under the country "US".
    place = Place(texts=("San Francisco, CA", "Toronto, ON"), countries=("US",), remote=False)

    assert is_in_canada(place) is True


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (Place(texts=("Remote",), countries=(), remote=True), False),
        (Place(texts=("Remote",), countries=("CA",), remote=True), True),
        (Place(texts=("Remote - Canada",), countries=(), remote=True), True),
    ],
    ids=["no_country", "canadian_country", "canada_in_the_text"],
)
def test_remote_counts_only_when_canada_is_named(place: Place, expected: bool) -> None:
    # Decided 2026-11-29: plain "Remote" usually means the company's home country, so counting
    # it would make US-only boards look Canadian. Alerts can opt into remote jobs anywhere
    # (Step 5); this check means Canada.
    assert is_in_canada(place) is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Toronto, ON", True),
        ("Oshawa, ON", True),  # a province code is enough
        ("London, ON", True),
        ("Waterloo / Ottawa / Ontario", True),
        ("Toronto Headquarters", True),
        ("Greater Toronto Area", True),
        ("Vancouver, BC; Toronto, Ontario", True),
        ("London", False),  # usually England: only "London, ON" counts
        ("Hamilton", False),  # New Zealand and Bermuda have one too
        ("Vancouver, BC", False),
        ("Remote - Canada", False),
        ("Ontario, California", False),
        ("Waterloo, Iowa", False),
        ("Cambridge, ONE campus", False),  # ON inside a word doesn't count
    ],
)
def test_mentions_ontario(text: str, expected: bool) -> None:
    assert mentions_ontario(text) is expected


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (Place(texts=("Toronto, ON",), countries=(), remote=None), True),
        (Place(texts=("Canada",), countries=("Canada",), remote=False, regions=("Ontario",)), True),
        (Place(texts=("Canada",), countries=("CA",), remote=True, regions=("ON",)), True),
        (Place(texts=("Canada",), countries=("Canada",), remote=False, regions=("BC",)), False),
        (Place(texts=("Remote - Canada",), countries=(), remote=True), False),
        (NOWHERE, False),
    ],
    ids=["text", "region_name", "region_code", "other_region", "remote_canada", "nowhere"],
)
def test_is_in_ontario(place: Place, expected: bool) -> None:
    # Any one signal is enough, as for Canada.
    assert is_in_ontario(place) is expected


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        (Place(texts=("North America",), countries=(), remote=True), True),
        (Place(texts=("Remote - Canada",), countries=(), remote=False), False),
        (Place(texts=("Remote - Canada",), countries=(), remote=None), True),
        (Place(texts=("Toronto, ON", "Remote US"), countries=(), remote=None), True),
        (Place(texts=("Toronto, ON",), countries=(), remote=None), False),
        (Place(texts=("Remotely located team",), countries=(), remote=None), False),
    ],
    ids=[
        "workplace_type_remote",
        "workplace_type_wins_over_text",
        "text_when_no_workplace_type",
        "any_text",
        "no_remote_word",
        "remote_inside_a_word",
    ],
)
def test_is_remote(place: Place, expected: bool) -> None:
    assert is_remote(place) is expected


# The Greater Toronto Area (decided 2026-12-18): Toronto, Durham, York, Peel and Halton.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Toronto, ON", True),
        ("Remote Toronto, ON Canada | Remote United States", True),
        ("CAN-ON-Mississauga", True),
        ("Brampton", True),  # names that mean the GTA on their own
        ("North York, M9M2Z7", True),
        ("Oakville, ON", True),  # names that need Ontario or Canada beside them
        ("Markham, Ontario, Canada", True),
        ("Burlington, Canada", True),
        ("Oakville", False),  # a head office Geotab lists on US jobs
        ("Burlington, VT", False),
        ("Aurora, IL", False),
        ("51 D Richmond Hill Rd., Staten Island, NY", False),
        ("Waterloo, ON", False),  # Ontario, but not near Toronto
        ("Ottawa, ON", False),
        ("Hamilton, ON", False),
        ("Ontario", False),  # no city: can't tell
    ],
)
def test_mentions_gta(text: str, expected: bool) -> None:
    assert mentions_gta(text) is expected


def test_ashby_reads_the_structured_city() -> None:
    job = {
        "location": "Canada",
        "address": {"postalAddress": {"addressLocality": "Burlington", "addressRegion": "Ontario"}},
    }

    place = job_place("ashby", job)

    assert place.localities == ("Burlington",)
    assert is_in_gta(place)


def test_a_structured_city_counts_only_in_ontario() -> None:
    in_vermont = Place(
        texts=("United States",),
        countries=("US",),
        remote=None,
        regions=("VT",),
        localities=("Burlington",),
    )

    assert not is_in_gta(in_vermont)


@pytest.mark.parametrize("text", ["Vaughan, On", "2239, Sheppard Ave, west, North York, M9M2Z7"])
def test_a_gta_place_is_in_ontario_and_canada(text: str) -> None:
    # Both were missed as Canada before: a lower-case province code, and no Canada word.
    place = Place(texts=(text,), countries=(), remote=None)

    assert (is_in_gta(place), is_in_ontario(place), is_in_canada(place)) == (True, True, True)
