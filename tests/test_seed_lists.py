"""Prove the SimplifyJobs list code: each board is found once, and downloads are cached.

respx stands in for GitHub, so no real network is used, and each test caches into its own
temporary folder (tmp_path).
"""

import gzip
import json
from pathlib import Path

import httpx
import pytest
import respx

from techjobradar.config import CONFIG_DIR, Seed, SimplifyList
from techjobradar.connectors.http_client import MAX_RETRIES
from techjobradar.discovery.seed_lists import (
    ListContents,
    ListDownload,
    ListedBoard,
    YcOssSeeds,
    boards_in_listings,
    download_list,
    load_seed_links,
    seeds_from_simplify,
    seeds_from_yc_oss,
)


def posting(company: str, url: str, *, active: bool = True) -> dict[str, object]:
    """A posting shaped like the real listings.json, with only the fields that matter here."""
    return {"company_name": company, "url": url, "active": active}


# --- Finding the boards in a list ---

LISTINGS = [
    posting("Stripe", "https://job-boards.greenhouse.io/Stripe/jobs/1"),
    posting("Stripe", "https://boards.greenhouse.io/stripe/jobs/2?ref=simplify", active=False),
    posting("Acme", "https://jobs.lever.co/acme/6ed76ce8"),
    posting("ACME Inc", "https://jobs.lever.co/acme/7fe87df9", active=False),
    posting("Acme", "https://jobs.lever.co/acme/8af98ea0", active=False),
    posting("", "https://jobs.ashbyhq.com/linear/3f0c1a2b"),
    posting("BigBank", "https://bigbank.wd3.myworkdayjobs.com/en-US/careers/job/1"),
    posting("BigBank", "https://wd5.myworkdaysite.com/recruiting/bigbank/careers/job/2"),
    posting("EuroCo", "https://job-boards.eu.greenhouse.io/euroco/jobs/3"),
    posting("SmallCo", "https://smallco.com/careers/4"),
    {"company_name": "NoLink"},
    "not a posting",
]


def test_every_board_once_with_the_name_most_postings_give() -> None:
    assert boards_in_listings(LISTINGS) == ListContents(
        boards=[
            # Two links, two spellings of the token: one board, spelled as first seen.
            ListedBoard("greenhouse", "Stripe", company="Stripe", postings=2),
            # Closed postings count too; "ACME Inc" loses to "Acme", 1 to 2.
            ListedBoard("lever", "acme", company="Acme", postings=3),
            # No company name given, so the token stands in.
            ListedBoard("ashby", "linear", company="linear", postings=1),
        ],
        unsupported={"workday": 2, "greenhouse-eu": 1},
        other_links=3,  # a company's own careers page, a posting without a link, not a posting
    )


def test_each_listed_board_becomes_a_seed_with_its_link() -> None:
    seeds = seeds_from_simplify(boards_in_listings(LISTINGS), group="simplify-newgrad")

    assert [(seed.group, seed.name, str(seed.careers_url)) for seed in seeds] == [
        ("simplify-newgrad", "Stripe", "https://job-boards.greenhouse.io/Stripe"),
        ("simplify-newgrad", "Acme", "https://jobs.lever.co/acme"),
        ("simplify-newgrad", "linear", "https://jobs.ashbyhq.com/linear"),
    ]


def test_an_empty_list_names_nothing() -> None:
    assert boards_in_listings([]) == ListContents(boards=[], unsupported={}, other_links=0)


def test_a_file_that_is_not_a_list_raises() -> None:
    # A JSON object instead of an array means the format changed: say so, don't return nothing.
    with pytest.raises(ValueError, match="expected a list of postings, got dict"):
        boards_in_listings({"postings": []})


# --- Seeds from yc-oss ---

YC_COMPANIES = [
    {"name": "Rose Rocket", "regions": ["Canada", "America / Canada"]},
    {"name": "MixRank", "regions": ["Canada", "Remote", "Fully Remote"]},
    {"name": "US Startup", "regions": ["America / Canada", "United States of America"]},
    {"name": "Remote Co", "regions": ["Remote", "Fully Remote"]},
    {"name": "No Regions"},
    {"name": "   ", "regions": ["Canada"]},
    {"regions": ["Canada"]},
    "not a company",
]


def test_yc_oss_gives_name_only_seeds_for_the_wanted_regions() -> None:
    assert seeds_from_yc_oss(YC_COMPANIES, ["Canada"]) == YcOssSeeds(
        seeds=[Seed(group="yc-oss", name="Rose Rocket"), Seed(group="yc-oss", name="MixRank")],
        # "America / Canada" means North America, so US Startup is left out with Remote Co
        # and No Regions.
        other_regions=3,
        unusable=3,  # a blank name, no name, not a company
    )


def test_any_one_wanted_region_is_enough() -> None:
    result = seeds_from_yc_oss(YC_COMPANIES, ["Canada", "Remote"])

    assert [seed.name for seed in result.seeds] == ["Rose Rocket", "MixRank", "Remote Co"]


def test_a_yc_oss_file_that_is_not_a_list_raises() -> None:
    with pytest.raises(ValueError, match="expected a list of companies, got dict"):
        seeds_from_yc_oss({"companies": []}, ["Canada"])


# --- Seeds from config/seed_links.txt ---


def test_the_example_links_file_is_valid() -> None:
    seeds, problems = load_seed_links(CONFIG_DIR / "seed_links.example.txt")

    assert [(seed.name, str(seed.careers_url)) for seed in seeds] == [
        ("linear", "https://jobs.ashbyhq.com/linear"),
        ("discord", "https://job-boards.greenhouse.io/discord/jobs/8945798002"),
        ("palantir", "https://jobs.lever.co/palantir"),
        ("genetec-inc", "https://apply.workable.com/genetec-inc/"),
    ]
    assert problems == []


LINK_LINES = [
    "# found with: site:jobs.ashbyhq.com Toronto",
    "https://jobs.ashbyhq.com/linear",
    "https://job-boards.greenhouse.io/discord/jobs/8945798002   # a posting link",
    "jobs.lever.co/palantir",
    "",
    "https://jobs.ashbyhq.com/Linear/b5d1c2e3   # the same board, other case",
    "https://bigbank.wd3.myworkdayjobs.com/en-US/careers",
    "https://www.example.com/careers#jobs",
    "not a link",
]


def test_each_board_link_is_a_seed_and_each_other_line_a_problem(tmp_path: Path) -> None:
    path = tmp_path / "seed_links.txt"
    path.write_text("\n".join(LINK_LINES) + "\n", encoding="utf-8")

    seeds, problems = load_seed_links(path)

    assert [(seed.group, seed.name) for seed in seeds] == [
        ("seed-links", "linear"),
        ("seed-links", "discord"),
        ("seed-links", "palantir"),
    ]
    assert {problem.where: problem.reason for problem in problems} == {
        "line 6": "same board as line 2",
        "line 7": "a link to workday, which isn't supported yet",
        # No space before "#", so "#jobs" is part of the link, not a note.
        "line 8": "not a link to a job board we know",
        "line 9": "not a link to a job board we know",
    }


def test_without_a_links_file_there_are_no_links(tmp_path: Path) -> None:
    assert load_seed_links(tmp_path / "seed_links.txt") == ([], [])


# --- Downloading and caching ---

LIST_URL = "https://lists.example.test/listings.json"
TEST_LIST = SimplifyList.model_validate({"name": "test-list", "url": LIST_URL})
VERSION_1 = [posting("Acme", "https://jobs.lever.co/acme/1")]
VERSION_2 = [*VERSION_1, posting("Beta", "https://jobs.ashbyhq.com/beta/2")]


def no_wait(seconds: float) -> None:
    """Stands in for time.sleep, so retries in these tests don't really wait."""


def ok(listings: list[object], etag: str) -> httpx.Response:
    """A 200 response carrying a list and its ETag."""
    return httpx.Response(200, json=listings, headers={"ETag": etag})


def cached_envelope(lists_dir: Path) -> dict[str, object]:
    """Read back what download_list cached for TEST_LIST."""
    return json.loads(gzip.decompress((lists_dir / "test-list.json.gz").read_bytes()))


def test_a_first_download_is_cached_with_its_etag(
    tmp_path: Path, client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(LIST_URL).mock(return_value=ok(VERSION_1, '"v1"'))

    result = download_list(client, TEST_LIST, tmp_path)

    assert "If-None-Match" not in route.calls.last.request.headers  # nothing cached yet
    assert (result.status, result.listings, result.error) == ("downloaded", VERSION_1, None)
    envelope = cached_envelope(tmp_path)
    assert envelope["url"] == LIST_URL
    assert envelope["etag"] == '"v1"'
    assert envelope["payload"] == VERSION_1
    assert list(tmp_path.iterdir()) == [tmp_path / "test-list.json.gz"]  # no .tmp file left


def test_an_unchanged_list_comes_from_the_cache(
    tmp_path: Path, client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.get(LIST_URL).mock(side_effect=[ok(VERSION_1, '"v1"'), httpx.Response(304)])
    first = download_list(client, TEST_LIST, tmp_path)

    second = download_list(client, TEST_LIST, tmp_path)

    assert route.calls.last.request.headers["If-None-Match"] == '"v1"'
    assert (second.status, second.listings, second.error) == ("unchanged", VERSION_1, None)
    assert second.downloaded_at == first.downloaded_at  # still the first copy


def test_a_changed_list_replaces_the_cache(
    tmp_path: Path, client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(LIST_URL).mock(side_effect=[ok(VERSION_1, '"v1"'), ok(VERSION_2, '"v2"')])
    download_list(client, TEST_LIST, tmp_path)

    second = download_list(client, TEST_LIST, tmp_path)

    assert (second.status, second.listings) == ("downloaded", VERSION_2)
    assert cached_envelope(tmp_path)["etag"] == '"v2"'


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ([httpx.Response(404)], "HTTP 404"),
        ([httpx.Response(500) for _ in range(MAX_RETRIES + 1)], "HTTP 500"),
        (
            [httpx.ConnectError("no route to host") for _ in range(MAX_RETRIES + 1)],
            "request failed: ConnectError",
        ),
        ([httpx.Response(200, text="<html>Try again later</html>")], "the response is not JSON"),
        ([httpx.Response(200, json={"jobs": []})], "expected a list of postings, got dict"),
    ],
    ids=["not_found", "server_error", "network_down", "not_json", "not_a_list"],
)
def test_a_failed_download_uses_the_cached_copy(
    tmp_path: Path,
    client: httpx.Client,
    respx_mock: respx.MockRouter,
    failure: list[object],
    reason: str,
) -> None:
    # Decided 2026-11-29: a failed download is not an empty list. Keep going with the last
    # good copy, marked stale, and say why.
    respx_mock.get(LIST_URL).mock(side_effect=[ok(VERSION_1, '"v1"'), *failure])
    first = download_list(client, TEST_LIST, tmp_path)

    second = download_list(client, TEST_LIST, tmp_path, sleep=no_wait)

    assert (second.status, second.listings) == ("stale", VERSION_1)
    assert second.downloaded_at == first.downloaded_at
    assert second.error is not None and second.error.startswith(reason)
    assert cached_envelope(tmp_path)["etag"] == '"v1"'  # the good copy was kept


def test_a_failed_first_download_has_no_listings(
    tmp_path: Path, client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.get(LIST_URL).respond(404)

    result = download_list(client, TEST_LIST, tmp_path)

    assert result == ListDownload("test-list", "failed", None, None, "HTTP 404")
    assert not (tmp_path / "test-list.json.gz").exists()


def test_an_unreadable_cache_is_ignored(
    tmp_path: Path, client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    (tmp_path / "test-list.json.gz").write_bytes(b"not gzip at all")
    route = respx_mock.get(LIST_URL).mock(return_value=ok(VERSION_1, '"v1"'))

    result = download_list(client, TEST_LIST, tmp_path)

    assert "If-None-Match" not in route.calls.last.request.headers  # nothing usable cached
    assert (result.status, result.listings) == ("downloaded", VERSION_1)
