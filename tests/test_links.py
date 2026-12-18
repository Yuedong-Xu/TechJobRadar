"""Prove parse_board_link reads the board from every link pattern we know, and nothing else."""

import pytest

from techjobradar.discovery.links import BoardLink, board_url, parse_board_link


@pytest.mark.parametrize(
    ("url", "source", "token"),
    [
        ("https://boards.greenhouse.io/discord", "greenhouse", "discord"),
        ("https://job-boards.greenhouse.io/discord/jobs/8945798002", "greenhouse", "discord"),
        ("https://boards.greenhouse.io/embed/job_board?for=discord", "greenhouse", "discord"),
        ("https://jobs.lever.co/palantir", "lever", "palantir"),
        ("https://jobs.lever.co/palantir/6ed76ce8-4156-4b60", "lever", "palantir"),
        ("https://jobs.ashbyhq.com/linear?utm_source=github", "ashby", "linear"),
        ("jobs.ashbyhq.com/linear", "ashby", "linear"),
        ("HTTPS://JOBS.LEVER.CO/palantir", "lever", "palantir"),
        ("https://apply.workable.com/genetec-inc/", "workable", "genetec-inc"),
        # A posting under the company's page, as the SimplifyJobs lists link to them.
        ("https://apply.workable.com/mila-2/j/0E7B5F4B21/", "workable", "mila-2"),
    ],
)
def test_supported_board_links(url: str, source: str, token: str) -> None:
    assert parse_board_link(url) == BoardLink(source, token, supported=True)


@pytest.mark.parametrize(
    ("url", "source"),
    [
        ("https://jobs.eu.lever.co/acme", "lever-eu"),
        ("https://job-boards.eu.greenhouse.io/acme/jobs/4512345", "greenhouse-eu"),
        ("https://boards.eu.greenhouse.io/acme", "greenhouse-eu"),
        ("https://job-boards.anz.greenhouse.io/acme", "greenhouse-anz"),
        ("https://acme.wd3.myworkdayjobs.com/en-US/Acme_Careers", "workday"),
        ("https://wd5.myworkdaysite.com/recruiting/acme/careers", "workday"),
        ("https://jobs.smartrecruiters.com/Acme", "smartrecruiters"),
        ("https://careers.smartrecruiters.com/Acme/jobs", "smartrecruiters"),
    ],
)
def test_unsupported_systems_are_named(url: str, source: str) -> None:
    assert parse_board_link(url) == BoardLink(source, token=None, supported=False)


@pytest.mark.parametrize(
    "url",
    [
        "https://www.acme.com/careers",
        "https://jobs.lever.co/",
        "https://boards.greenhouse.io/embed/job_board",
        "https://jobs.ashbyhq.com/acme%2Fjobs",
        "https://[broken",
        "not a link",
        # Workable's own short link to a posting (its API's `url` field) leaves the company out.
        "https://apply.workable.com/j/54A244302B",
        "https://apply.workable.com/api/v1/widget/accounts/acme",
    ],
    ids=[
        "own_careers_page",
        "no_board_in_path",
        "embed_without_board",
        "characters_not_allowed",
        "malformed",
        "not_a_link",
        "workable_short_link",
        "workable_api",
    ],
)
def test_other_links_are_not_boards(url: str) -> None:
    assert parse_board_link(url) is None


@pytest.mark.parametrize("source", ["greenhouse", "lever", "ashby", "workable"])
def test_a_board_url_reads_back_as_the_same_board(source: str) -> None:
    assert parse_board_link(board_url(source, "acme")) == BoardLink(source, "acme", supported=True)
