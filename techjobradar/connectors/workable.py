"""Workable connector: the public list of an account's published jobs. See docs/sources.md.

Workable documents these "public endpoints" for a company that builds its own careers page
(https://help.workable.com/hc/en-us/articles/115012771647). No key is needed.
"""

from typing import Any

from techjobradar.connectors.base import Connector


class WorkableConnector(Connector):
    """Lists every published job of a Workable account, with descriptions."""

    source = "workable"

    def list_url(self, token: str) -> str:
        """Return the list URL; details=true adds each job's description.

        Workable documents https://www.workable.com/api/accounts/{token}?details=true, which
        answers with a redirect (HTTP 302) to this address. Asking here directly saves one
        request per board, and httpx doesn't follow redirects unless told to.
        """
        return f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true"

    def extract_jobs(self, payload: Any) -> Any:
        """Return one job per posting, carrying all of its locations.

        Workable lists a job once for each of its locations: a job open in Boston and Hartford
        comes back as two entries with the same shortcode, each holding one location. They are
        joined back into one job (the first entry, with every entry's locations), so the job
        counts once and keeps all its places. The payload itself is not changed: it is saved
        exactly as it came.
        """
        jobs = payload["jobs"]
        if not isinstance(jobs, list):
            return jobs  # the base class reports a body without a job list
        joined: list[Any] = []
        by_shortcode: dict[str, dict[str, Any]] = {}
        for job in jobs:
            shortcode = job.get("shortcode") if isinstance(job, dict) else None
            if not isinstance(shortcode, str):
                joined.append(job)  # the loader skips a job without an id, and logs why
                continue
            first = by_shortcode.get(shortcode)
            if first is None:
                # A copy with its own locations list, so the payload stays as it came.
                first = by_shortcode[shortcode] = {**job, "locations": _locations(job)}
                joined.append(first)
            else:
                first["locations"] += [
                    place for place in _locations(job) if place not in first["locations"]
                ]
        return joined


def _locations(job: dict[str, Any]) -> list[Any]:
    """Return a new list holding a job's locations; an empty one if it has none."""
    locations = job.get("locations")
    return list(locations) if isinstance(locations, list) else []
