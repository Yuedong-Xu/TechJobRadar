"""Prove boards_in_listings finds every board a SimplifyJobs list links to, once each."""

import pytest

from techjobradar.discovery.seed_lists import ListContents, ListedBoard, boards_in_listings


def posting(company: str, url: str, *, active: bool = True) -> dict[str, object]:
    """A posting shaped like the real listings.json, with only the fields that matter here."""
    return {"company_name": company, "url": url, "active": active}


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
