"""Greenhouse Job Board API connector. Fields and quirks: docs/sources.md."""

from typing import Any

from techjobradar.connectors.base import Connector


class GreenhouseConnector(Connector):
    """Lists every job on a Greenhouse board, with descriptions and pay ranges."""

    source = "greenhouse"

    def list_url(self, token: str) -> str:
        """Return the list URL; content and pay_transparency add descriptions and pay."""
        return (
            f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
            "?content=true&pay_transparency=true"
        )

    def extract_jobs(self, payload: Any) -> Any:
        """Return the "jobs" list; the response also has "meta" with the total."""
        return payload["jobs"]
