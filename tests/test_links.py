"""Prove parse_board_link reads the board from every link pattern we know, and nothing else."""

import pytest

from techjobradar.discovery.links import (
    SUPPORTED_HOSTS,
    UNSUPPORTED_DOMAINS,
    UNSUPPORTED_HOSTS,
    BoardLink,
    board_url,
    parse_board_link,
)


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
        # Systems that give each company its own host, as the SimplifyJobs lists link to them.
        ("https://careers-acme.icims.com/jobs/48349/job", "icims"),
        ("https://acme.jibeapply.com/jobs/22615", "jibe"),
        ("https://acme.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/job/1", "oracle"),
        ("https://acme.taleo.net/careersection/2/jobdetail.ftl?job=1", "taleo"),
        ("https://acme.jobs2web.com/job/Toronto-Data-Analyst/1392040233/", "successfactors"),
        ("https://recruiting.ultipro.ca/ACM5000ACME/JobBoard/1/OpportunityDetail", "ukg"),
        ("https://acme.rec.pro.ukg.net/ACM1500ACME/JobBoard/1/OpportunityDetail", "ukg"),
        ("https://secure4.saashr.com/ta/6052029.careers", "ukg"),
        ("https://jobs.dayforcehcm.com/en-US/acme/candidateportal/jobs/32050", "dayforce"),
        ("https://sjobs.brassring.com/TGnewUI/Search/home/HomeWithPreLoad", "brassring"),
        ("https://acme.eightfold.ai/careers/job/1133912499916", "eightfold"),
        ("https://acme.avature.net/en_US/careers/JobDetail/61501", "avature"),
        ("https://jobs.jobvite.com/acme/job/ohs2zfw4", "jobvite"),
        ("https://recruiting.paylocity.com/Recruiting/Jobs/Details/4372257", "paylocity"),
        ("https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html", "adp"),
        ("https://acme.bamboohr.com/careers/235/", "bamboohr"),
        ("https://acme.applytojob.com/apply/xVVrm9JxSD/Data-Analyst", "jazzhr"),
        ("https://acme.breezy.hr/p/695264e84c5c/apply", "breezy"),
        ("https://acme.recruitee.com/o/data-analyst", "recruitee"),
        ("https://ats.rippling.com/acme/jobs/05ce7384", "rippling"),
        ("https://acme.na.teamtailor.com/jobs/7652424-data-analyst", "teamtailor"),
        ("https://acme.pinpointhq.com/en/postings/f8d6b3e3", "pinpoint"),
        ("https://acme.careers.hibob.com/jobs/2fd6df7d", "hibob"),
        ("https://acme.yello.co/jobs/0m3IMV1LeGFu8D0t3z_1zQ", "yello"),
        ("https://www.comeet.com/jobs/acme/43.001/data-analyst/B7.765", "comeet"),
    ],
)
def test_unsupported_systems_are_named(url: str, source: str) -> None:
    assert parse_board_link(url) == BoardLink(source, token=None, supported=False)


@pytest.mark.parametrize(
    "url",
    [
        # As the SimplifyJobs lists link to them: on the company's own domain, labelled.
        "https://jobs.acme.com/job/Toronto-Data-Analyst-ON-M5H-1H1/608855217/?ats=successfactors",
        # A brand part before /job/, and no label.
        "https://careers.acme.com/acme/job/London-Analyst-SE1-2AF/1415240333/",
        "https://careers.acme.com/job/Ottawa-Product-Engineering-Co-Op-ON/1432258100",
        # A career site SAP hosts.
        "https://acme.jobs.hr.cloud.sap/us/job/Columbus-Software-Intern-OH/1426878200/",
    ],
    ids=["own_domain_labelled", "brand_part", "no_closing_slash", "sap_hosted"],
)
def test_successfactors_job_pages_are_known_by_their_path(url: str) -> None:
    assert parse_board_link(url) == BoardLink("successfactors", token=None, supported=False)


@pytest.mark.parametrize(
    "url",
    [
        "https://jobs.acme.com/job/Toronto-Data-Analyst/",
        "https://jobs.acme.com/jobs/Toronto-Data-Analyst/608855217/",
        "https://jobs.acme.com/job/608855217/",
        "https://jobs.acme.com/job/Toronto-Data-Analyst/123/",
        "https://jobs.acme.com/job/Toronto/Data-Analyst/608855217/",
    ],
    ids=["no_id", "jobs_not_job", "no_title", "number_too_short", "two_parts_between"],
)
def test_other_job_paths_on_a_company_domain_are_not_successfactors(url: str) -> None:
    # Still a company's own site, which may front a board we fetch directly.
    assert parse_board_link(url) is None


def test_a_supported_board_link_is_never_read_as_successfactors() -> None:
    # Supported hosts are read first, so a path of the job-page form changes nothing there.
    url = "https://job-boards.greenhouse.io/acme/job/Toronto-Data-Analyst/608855217/"
    assert parse_board_link(url) == BoardLink("greenhouse", "acme", supported=True)


def test_no_unsupported_system_has_the_name_of_a_supported_one() -> None:
    # The simplify connector loads every unsupported system's postings from the SimplifyJobs
    # lists, so a supported ATS among them would have each posting loaded twice.
    unsupported = {*UNSUPPORTED_HOSTS.values(), *UNSUPPORTED_DOMAINS.values()}
    assert not unsupported & set(SUPPORTED_HOSTS.values())


@pytest.mark.parametrize("host", sorted(SUPPORTED_HOSTS))
def test_another_host_of_a_supported_ats_is_no_unsupported_system(host: str) -> None:
    # For the same reason: a supported ATS's domain, such as greenhouse.io, must not be an
    # unsupported domain, or links to its other hosts would be loaded from the lists too.
    parent = host.split(".", 1)[1]  # greenhouse.io for boards.greenhouse.io
    assert parse_board_link(f"https://other.{parent}/acme") is None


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
        # A host that only looks like a system's: whole labels are compared.
        "https://notbamboohr.com/careers",
        "https://acme.bamboohr.com.example.org/careers",
        # A company's own jobs site: it may front a board we fetch directly.
        "https://acme.jobs/en/jobs/1",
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
        "lookalike_domain",
        "domain_inside_another_host",
        "company_jobs_domain",
    ],
)
def test_other_links_are_not_boards(url: str) -> None:
    assert parse_board_link(url) is None


@pytest.mark.parametrize("source", ["greenhouse", "lever", "ashby", "workable"])
def test_a_board_url_reads_back_as_the_same_board(source: str) -> None:
    assert parse_board_link(board_url(source, "acme")) == BoardLink(source, "acme", supported=True)
