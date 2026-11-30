"""Ashby Job Postings API connector. Fields and quirks: docs/sources.md."""

from typing import Any

from techjobradar.connectors.base import Connector


class AshbyConnector(Connector):
    """Lists every job on an Ashby job board, with compensation."""

    source = "ashby"

    def list_url(self, token: str) -> str:
        """Return the list URL; includeCompensation adds pay data."""
        return f"https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true"

    def extract_jobs(self, payload: Any) -> Any:
        """Return the "jobs" list; the response also has "apiVersion"."""
        return payload["jobs"]
