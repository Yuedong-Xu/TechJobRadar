"""Fixtures shared by every test file. pytest loads this file automatically."""

from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture
def client() -> Iterator[httpx.Client]:
    """A plain httpx client. respx answers its requests, so nothing reaches the network."""
    with httpx.Client() as new_client:
        yield new_client
