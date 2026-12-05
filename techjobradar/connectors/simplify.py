"""SimplifyJobs lists as a job source, for their Workday postings. See docs/sources.md.

Workday's terms forbid fetching its career sites (PLAN.md, "Workday through SimplifyJobs"),
so the Workday postings come from the SimplifyJobs listings.json files on GitHub instead.
One list is one board: the token is the repo name, such as "New-Grad-Positions".
"""

from typing import Any

from techjobradar.connectors.base import Connector
from techjobradar.discovery.links import parse_board_link

# The ATSs whose postings are kept. Greenhouse, Lever and Ashby are left out on purpose:
# those boards are fetched directly, so keeping them here would load each posting twice.
KEPT_SYSTEMS = frozenset({"workday"})


class SimplifyConnector(Connector):
    """Lists the open Workday postings in one SimplifyJobs list."""

    source = "simplify"

    def list_url(self, token: str) -> str:
        """Return the raw listings.json on the repo's default branch, dev."""
        return f"https://raw.githubusercontent.com/SimplifyJobs/{token}/dev/.github/scripts/listings.json"

    def extract_jobs(self, payload: Any) -> Any:
        """Return the postings that are open, shown on the list and on a kept ATS.

        The file keeps closed postings (active false) and hidden ones (is_visible false);
        both count as "not on the board", so the closing rule closes them after two runs.
        """
        if not isinstance(payload, list):
            raise TypeError(f"listings.json should be a list, not a {type(payload).__name__}")
        return [posting for posting in payload if _is_kept(posting)]


def _is_kept(posting: Any) -> bool:
    """Return True for an open, visible posting whose link is on a kept ATS."""
    if not (posting["active"] and posting["is_visible"]):
        return False
    link = parse_board_link(posting["url"])
    return link is not None and link.source in KEPT_SYSTEMS
