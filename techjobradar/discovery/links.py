"""Read which job board a link points to.

For Greenhouse, Lever, Ashby and Workable links this returns the board token, so discovery can
check that board instead of guessing it from the company name. For job-board systems we know
but don't fetch (Workday, SmartRecruiters, iCIMS and others, and the regional Greenhouse and
Lever instances) it names the system: discovery reports those links instead of skipping them
silently, and the simplify connector loads the postings the SimplifyJobs lists carry for them.
Systems are known by their host, except SuccessFactors job pages on a company's own domain,
which are known by their path (SUCCESSFACTORS_JOB_PAGE).
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from techjobradar.config import TOKEN_PATTERN

# Supported hosts. The board token is the first part of the path, as in
# https://jobs.lever.co/palantir or https://jobs.lever.co/palantir/<posting id>.
SUPPORTED_HOSTS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "apply.workable.com": "workable",
}

# First parts of a path that name no board, on a supported host. On Workable, /j/<shortcode>
# is a job's short link, which leaves the company out, and /api/ is the API itself.
NOT_A_BOARD = {
    "apply.workable.com": {"j", "api"},
}

# Job-board systems we recognise but don't fetch (docs/sources.md says why), in two tables,
# plus SuccessFactors job pages, known by their path (below the tables). The simplify
# connector loads the postings the SimplifyJobs lists carry for every one of them, so no name
# in them may be a supported ATS: its postings would be loaded twice (tests/test_links.py
# checks).
#
# Hosts matched exactly. The regional Greenhouse and Lever instances go here, host by host,
# because their parent domains are supported; which API serves them (EU; Australia and New
# Zealand) is not checked yet. SmartRecruiters' API allows only LinkedIn's crawler in its
# robots.txt.
UNSUPPORTED_HOSTS = {
    "jobs.eu.lever.co": "lever-eu",
    "boards.eu.greenhouse.io": "greenhouse-eu",
    "job-boards.eu.greenhouse.io": "greenhouse-eu",
    "boards.anz.greenhouse.io": "greenhouse-anz",
    "job-boards.anz.greenhouse.io": "greenhouse-anz",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "careers.smartrecruiters.com": "smartrecruiters",
}
# Domains matched with any subdomain, because these systems give each company its own host,
# such as acme.wd3.myworkdayjobs.com, careers-acme.icims.com or acme.fa.us2.oraclecloud.com
# (or a path on a shared host, such as wd5.myworkdaysite.com/recruiting/acme/careers). Each
# was seen in the SimplifyJobs lists' links on 2026-12-18. A company's own domain, such as
# amazon.jobs, is not listed: it may front a board we fetch directly, as stripe.com fronts
# Stripe's Greenhouse board, and its postings would then be loaded twice. The one exception
# is a SuccessFactors job page, known by its path instead (SUCCESSFACTORS_JOB_PAGE).
UNSUPPORTED_DOMAINS = {
    "myworkdayjobs.com": "workday",
    "myworkdaysite.com": "workday",
    "icims.com": "icims",
    "jibeapply.com": "jibe",  # Jibe, an iCIMS company
    "oraclecloud.com": "oracle",  # Oracle Recruiting Cloud
    "taleo.net": "taleo",  # Oracle's older ATS
    "jobs2web.com": "successfactors",  # SAP SuccessFactors' career sites
    "ultipro.com": "ukg",
    "ultipro.ca": "ukg",
    "ukg.net": "ukg",
    "saashr.com": "ukg",  # UKG Ready
    "dayforcehcm.com": "dayforce",
    "brassring.com": "brassring",
    "eightfold.ai": "eightfold",
    "avature.net": "avature",
    "jobvite.com": "jobvite",
    "paylocity.com": "paylocity",
    "adp.com": "adp",
    "bamboohr.com": "bamboohr",
    "applytojob.com": "jazzhr",
    "breezy.hr": "breezy",
    "recruitee.com": "recruitee",
    "rippling.com": "rippling",
    "teamtailor.com": "teamtailor",
    "pinpointhq.com": "pinpoint",
    "hibob.com": "hibob",
    "yello.co": "yello",
    "comeet.com": "comeet",
}

# SuccessFactors job pages, known by their path. SAP SuccessFactors' career sites (Career Site
# Builder) usually run on the company's own domain, such as jobs.scotiabank.com, but every job
# page is /job/<location and title>/<numeric id>/, sometimes after a brand part, as in
# careers.ey.com/ey/job/London-Analyst/1415240333/ (SAP KBA 2226460 and 3110439). The page is
# SuccessFactors' own, so unlike other company domains it can't front a board we fetch. On
# 2026-12-19 the SimplifyJobs lists labelled 1,274 links ats=successfactors, all of this form,
# and only 8 other links had it (EY and Dover, both on SuccessFactors). Their ids have 8 to 10
# digits; requiring six leaves out short numbers, such as a page number.
SUCCESSFACTORS_JOB_PAGE = re.compile(r"/job/[^/]+/\d{6,}/?$")

# The public page of each supported board. parse_board_link reads these back.
BOARD_URLS = {
    "greenhouse": "https://job-boards.greenhouse.io/{token}",
    "lever": "https://jobs.lever.co/{token}",
    "ashby": "https://jobs.ashbyhq.com/{token}",
    "workable": "https://apply.workable.com/{token}",
}


@dataclass(frozen=True)
class BoardLink:
    """The job board a link points to."""

    source: str  # a supported ATS, such as "lever", or an unsupported system, such as "workday"
    token: str | None  # the board token; None for unsupported systems
    supported: bool


def parse_board_link(url: str) -> BoardLink | None:
    """Return the job board a link points to, or None if it isn't a job-board link we know.

    A link without a scheme, such as jobs.lever.co/palantir, is read as https.
    """
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
    except ValueError:  # a malformed link, such as "https://[broken"
        return None
    path = [segment for segment in parts.path.split("/") if segment]

    if host in SUPPORTED_HOSTS:
        source = SUPPORTED_HOSTS[host]
        token = path[0] if path else None
        if source == "greenhouse" and token == "embed":
            # An embedded board names itself in the query: /embed/job_board?for=acme
            values = parse_qs(parts.query).get("for")
            token = values[0] if values else None
        if token in NOT_A_BOARD.get(host, set()):
            return None
        if token is None or not re.fullmatch(TOKEN_PATTERN, token):
            return None
        return BoardLink(source, token, supported=True)

    if host in UNSUPPORTED_HOSTS:
        return BoardLink(UNSUPPORTED_HOSTS[host], token=None, supported=False)
    system = _system_by_domain(host)
    if system is not None:
        return BoardLink(system, token=None, supported=False)
    if SUCCESSFACTORS_JOB_PAGE.search(parts.path):
        return BoardLink("successfactors", token=None, supported=False)
    return None


def _system_by_domain(host: str) -> str | None:
    """Return the system of the UNSUPPORTED_DOMAINS domain the host is, or is under, if any.

    The host is looked up whole, then without its first label, and so on:
    careers-acme.icims.com, then icims.com. Each step is one dictionary lookup, and whole
    labels are compared, so notbamboohr.com is not BambooHR.
    """
    labels = host.split(".")
    for start in range(len(labels) - 1):  # stop before the last label: "com" alone is no domain
        system = UNSUPPORTED_DOMAINS.get(".".join(labels[start:]))
        if system is not None:
            return system
    return None


def board_url(source: str, token: str) -> str:
    """Return the public page of a board on a supported ATS."""
    return BOARD_URLS[source].format(token=token)
