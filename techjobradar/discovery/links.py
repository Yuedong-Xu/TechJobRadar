"""Read which job board a link points to.

For Greenhouse, Lever, Ashby and Workable links this returns the board token, so discovery can
check that board instead of guessing it from the company name. For job-board systems we know
but don't fetch (the regional Greenhouse and Lever instances, Workday, SmartRecruiters) it
names the system, so discovery reports them instead of skipping them silently.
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

# Job-board systems we recognise but don't fetch (docs/sources.md says why). Which API serves
# the regional Greenhouse instances (EU; Australia and New Zealand) is not checked yet.
# SmartRecruiters' API allows only LinkedIn's crawler in its robots.txt.
UNSUPPORTED_HOSTS = {
    "jobs.eu.lever.co": "lever-eu",
    "boards.eu.greenhouse.io": "greenhouse-eu",
    "job-boards.eu.greenhouse.io": "greenhouse-eu",
    "boards.anz.greenhouse.io": "greenhouse-anz",
    "job-boards.anz.greenhouse.io": "greenhouse-anz",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "careers.smartrecruiters.com": "smartrecruiters",
}
# Workday gives each company its own subdomain, such as acme.wd3.myworkdayjobs.com, or a
# path on a shared host, such as wd5.myworkdaysite.com/recruiting/acme/careers.
WORKDAY_DOMAINS = (".myworkdayjobs.com", ".myworkdaysite.com")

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
    if host.endswith(WORKDAY_DOMAINS):  # endswith accepts a tuple: any one of them
        return BoardLink("workday", token=None, supported=False)
    return None


def board_url(source: str, token: str) -> str:
    """Return the public page of a board on a supported ATS."""
    return BOARD_URLS[source].format(token=token)
