"""SimplifyJobs lists as a job source, for the job-board systems we don't fetch. See
docs/sources.md.

Workday's terms forbid fetching its career sites (PLAN.md, "Workday through SimplifyJobs"),
and other systems, such as SmartRecruiters, don't allow it or need a key, so their postings
come from the SimplifyJobs listings.json files on GitHub instead (PLAN.md, "Other systems
through SimplifyJobs"). No request goes to those systems. One list is one board: the token
is the repo name, such as "New-Grad-Positions".

The file has no documented schema and can change without notice, so extract_jobs checks
the fields TechJobRadar reads before using any posting (check_format below).
"""

import logging
from typing import Any

from techjobradar.connectors.base import Connector
from techjobradar.discovery.links import parse_board_link

logger = logging.getLogger(__name__)

# Every field TechJobRadar reads from a posting, and the type it must have. A field that
# is renamed or changes type would otherwise fail quietly: a renamed "locations" would make
# every posting look outside Canada, and the Canada alerts would just stop.
REQUIRED_FIELDS: dict[str, type] = {
    "id": str,
    "title": str,
    "url": str,
    "company_name": str,
    "locations": list,
    "active": bool,
    "is_visible": bool,
    "date_posted": int,
}

# A field bad in more than this share of postings is a format change, and the whole list
# fails. Below it, the bad postings are a few broken rows (the list takes contributions
# from anyone): they are left out and logged, and the rest still load.
FORMAT_CHANGE_SHARE = 0.5


class SimplifyConnector(Connector):
    """Lists the open postings in one SimplifyJobs list that are on systems we don't fetch."""

    source = "simplify"

    def list_url(self, token: str) -> str:
        """Return the raw listings.json on the repo's default branch, dev."""
        return f"https://raw.githubusercontent.com/SimplifyJobs/{token}/dev/.github/scripts/listings.json"

    def extract_jobs(self, payload: Any) -> Any:
        """Return the well-formed, open, shown postings on systems we don't fetch (_is_kept).

        Raises ValueError or TypeError if the file's format changed (check_format); the base
        class turns that into a failed fetch, which makes the run exit with 1.
        The file keeps closed postings (active false) and hidden ones (is_visible false);
        both count as "not on the board", so the closing rule closes them after two runs.
        """
        bad_rows = check_format(payload)
        return [
            posting
            for position, posting in enumerate(payload)
            if position not in bad_rows and _is_kept(posting)
        ]


def check_format(payload: Any) -> set[int]:
    """Raise if listings.json no longer has the format we read; else return the bad rows.

    The result is the positions of postings with a missing or mistyped field. Each such
    field is logged with how many postings it spoils, so no posting is dropped silently.
    """
    if not isinstance(payload, list):
        raise TypeError(f"listings.json should be a list, not a {type(payload).__name__}")
    bad_rows: set[int] = set()
    for field, kind in REQUIRED_FIELDS.items():
        bad = {
            position
            for position, posting in enumerate(payload)
            if not (isinstance(posting, dict) and isinstance(posting.get(field), kind))
        }
        if len(bad) > len(payload) * FORMAT_CHANGE_SHARE:
            raise ValueError(
                f"format changed: {field!r} is missing or not a {kind.__name__}"
                f" in {len(bad)} of {len(payload)} postings"
            )
        if bad:
            logger.warning(
                "postings left out: a field is missing or has the wrong type",
                extra={"field": field, "postings": len(bad)},
            )
        bad_rows |= bad
    return bad_rows


def _is_kept(posting: dict[str, Any]) -> bool:
    """Return True for an open, visible posting on a job-board system we know but don't fetch.

    Those are the unsupported systems in discovery/links.py: Workday, SmartRecruiters, iCIMS
    and others, including SuccessFactors job pages on a company's own domain, which links.py
    knows by their path. Left out:
    - postings on Greenhouse, Lever, Ashby and Workable, whose boards are fetched directly:
      keeping them here would load each posting twice;
    - other links to a company's own site, such as amazon.jobs, or to no system we know: the
      site may front a board we fetch directly, as stripe.com fronts Stripe's Greenhouse board.
    So each posting comes from one place. When a system becomes supported, its postings
    leave the lists' boards with no change here.
    """
    if not (posting["active"] and posting["is_visible"]):
        return False
    link = parse_board_link(posting["url"])
    return link is not None and not link.supported
