"""Lever Postings API connector. Fields and quirks: docs/sources.md."""

from typing import Any

from techjobradar.connectors.base import Connector


class LeverConnector(Connector):
    """Lists every published posting on a Lever job site."""

    source = "lever"

    def list_url(self, token: str) -> str:
        """Return the list URL on Lever's global instance; EU-hosted sites are out of scope."""
        return f"https://api.lever.co/v0/postings/{token}?mode=json"

    def extract_jobs(self, payload: Any) -> Any:
        """Return the payload itself: Lever's whole response is the list of postings."""
        return payload
