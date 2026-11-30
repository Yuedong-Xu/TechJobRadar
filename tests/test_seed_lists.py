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

from techjobradar.config import Seed, SimplifyList
from techjobradar.connectors.http_client import MAX_RETRIES
from techjobradar.discovery.seed_lists import (
    ListContents,
    ListDownload,
    ListedBoard,
    YcOssSeeds,
    boards_in_listings,
    download_list,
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
