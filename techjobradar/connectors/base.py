"""The interface every job-board connector implements, and the fetch logic they share.

A connector knows two things about its source: the URL that lists a board's jobs
(list_url) and where the jobs sit in the response (extract_jobs). Fetching, retrying
and deciding what happened is the same for every source, so it lives here in
Connector.fetch. Connectors return raw data only, with no cleaning or business logic.
"""

import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

import httpx

from techjobradar.connectors.http_client import get_with_retries

FetchStatus = Literal["success", "empty", "not_found", "failed"]


@dataclass(frozen=True)
class FetchResult:
    """What happened when one board was fetched once."""

    source: str
    token: str
    url: str
    status: FetchStatus
    http_status: int | None  # None when no response arrived at all
    job_count: int | None  # None unless the response held a job list
    payload: Any  # the parsed JSON body, untouched; None unless it held a job list
    error: str | None
    fetched_at: datetime


def classify(http_status: int | None, jobs: list[Any] | None) -> FetchStatus:
    """Decide a fetch's status from its final HTTP status and the jobs found.

    http_status is None when no response arrived (for example, the network kept failing).
    jobs is the job list from a 200 response, or None when there is no usable list:
    the status wasn't 200, or the body wasn't the JSON we expected.
    """
    if http_status == 404 and jobs is None:
        return "not_found"
    if http_status == 200:
        if jobs:
            return "success"
        elif jobs == []:
            return "empty"
        elif jobs is None:
            return "failed"

    return "failed"


class Connector(ABC):
    """One job-board source. A subclass sets `source` and implements two methods."""

    source: ClassVar[str]  # for example "greenhouse"; stored with every result

    @abstractmethod
    def list_url(self, token: str) -> str:
        """Return the URL that lists every published job on the board named token."""

    @abstractmethod
    def extract_jobs(self, payload: Any) -> Any:
        """Return the job list inside a parsed response. May raise if it isn't there."""

    def fetch(
        self,
        client: httpx.Client,
        token: str,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> FetchResult:
        """Fetch one board once and report what happened.

        Network errors and unexpected bodies become status "failed" instead of
        exceptions, so one broken board can't stop a run. sleep is passed on to
        get_with_retries, so tests don't really wait.
        """
        url = self.list_url(token)
        http_status: int | None = None
        payload: Any = None
        jobs: list[Any] | None = None
        try:
            response = get_with_retries(client, url, sleep=sleep)
            http_status = response.status_code
            payload, jobs, error = self._read_jobs(response)
        except httpx.HTTPError as exc:
            error = f"{type(exc).__name__}: {exc}"

        return FetchResult(
            source=self.source,
            token=token,
            url=url,
            status=classify(http_status, jobs),
            http_status=http_status,
            job_count=None if jobs is None else len(jobs),
            payload=payload,
            error=error,
            fetched_at=datetime.now(UTC),
        )

    def _read_jobs(self, response: httpx.Response) -> tuple[Any, list[Any] | None, str | None]:
        """Return (payload, jobs, error) for a response; jobs is None if there is no list."""
        if response.status_code != 200:
            return None, None, f"HTTP {response.status_code}"
        try:
            payload = response.json()
            jobs = self.extract_jobs(payload)
        except (ValueError, KeyError, TypeError) as exc:
            return None, None, f"Unexpected response body: {type(exc).__name__}: {exc}"
        if not isinstance(jobs, list):
            return None, None, f"Unexpected response body: jobs is a {type(jobs).__name__}"
        return payload, jobs, None
