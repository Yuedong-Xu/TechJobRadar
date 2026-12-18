"""A polite HTTP client for job-board APIs.

Every request sends a User-Agent with a contact email and has a timeout.
Temporary failures (429, 5xx, timeouts, dropped connections) are retried with
exponential backoff and jitter. Other responses, such as 404, are returned at once.
"""

import logging
import os
import random
import time
from collections.abc import Callable, Mapping
from importlib.metadata import version

import httpx

logger = logging.getLogger(__name__)

# The value in .env.example. Refusing it stops a fresh clone from sending a fake address.
PLACEHOLDER_EMAIL = "you@example.com"

# Give up if connecting takes over 10 s, or if any other step (such as waiting
# for the next piece of the response) takes over 30 s.
TIMEOUT = httpx.Timeout(30.0, connect=10.0)

MAX_RETRIES = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 30.0

# If a server asks us to wait longer than this, stop and let the next hourly run try again.
MAX_RETRY_AFTER_SECONDS = 60

# The request got no proper response, so the same request may work next time.
RETRYABLE_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)


def get_contact_email() -> str:
    """Return TJR_CONTACT_EMAIL, or raise a clear error if it is missing or the placeholder."""
    email = os.environ.get("TJR_CONTACT_EMAIL", "").strip()
    if not email or email == PLACEHOLDER_EMAIL:
        raise RuntimeError(
            "TJR_CONTACT_EMAIL is not set. Add your email to .env (see .env.example), "
            "and run commands through make so .env is loaded."
        )
    return email


def user_agent() -> str:
    """Return the User-Agent header, e.g. 'TechJobRadar/0.0.1 (contact: me@example.org)'."""
    project_version = version("techjobradar")
    return f"TechJobRadar/{project_version} (contact: {get_contact_email()})"


def make_client() -> httpx.Client:
    """Return an httpx.Client that sends our User-Agent and uses our timeouts."""
    return httpx.Client(headers={"User-Agent": user_agent()}, timeout=TIMEOUT)


def should_retry(status_code: int) -> bool:
    """Return True for statuses worth retrying: 429 (too many requests) and any 5xx."""
    return status_code == 429 or 500 <= status_code <= 599


def retry_after_seconds(response: httpx.Response) -> int | None:
    """Return the wait the Retry-After header asks for, in seconds, or None if there is none.

    Only the seconds form ("120") is understood. The date form is ignored, so the
    caller falls back to its own backoff.
    """
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0, int(value))
    except ValueError:
        return None


def backoff_delay(attempt: int) -> float:
    """Return how many seconds to wait before the next retry.

    attempt is 0 before the first retry, 1 before the second, 2 before the third.
    The wait grows exponentially (doubling) from BACKOFF_BASE_SECONDS, never exceeds
    BACKOFF_MAX_SECONDS, and has random jitter so that clients that failed at the
    same moment don't all retry at the same moment.
    """
    limit = BACKOFF_BASE_SECONDS * 2**attempt
    limit = min(limit, BACKOFF_MAX_SECONDS)
    # Equal jitter: wait at least half the limit, so we never retry right away,
    # plus a random part, so retries from many clients spread out.
    return random.uniform(limit / 2, limit)


def get_with_retries(
    client: httpx.Client,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    max_retries: int = MAX_RETRIES,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """GET url, retrying temporary failures up to max_retries times, and return the response.

    headers are sent with every try, on top of the client's own (such as the User-Agent):
    for example If-None-Match, which asks the server to answer 304 if nothing has changed.
    The final response is returned whatever its status (200, 304, 404, 503 ...); the caller
    decides what it means. If the network still fails on the last try, the httpx error
    is raised. sleep is a parameter so tests can record the waits instead of waiting.
    """
    for attempt in range(max_retries):
        try:
            response = client.get(url, headers=headers)
        except RETRYABLE_ERRORS as error:
            delay = backoff_delay(attempt)
            logger.warning("Retrying %s in %.1f s after %s", url, delay, type(error).__name__)
            sleep(delay)
            continue

        if not should_retry(response.status_code):
            return response

        retry_after = retry_after_seconds(response)
        if retry_after is not None and retry_after > MAX_RETRY_AFTER_SECONDS:
            return response
        # Retry-After is the least we wait, never less than our own backoff: Workable's 429s
        # say "Retry-After: 0" while its limit still holds, so retrying at once only adds to it.
        delay = max(retry_after or 0, backoff_delay(attempt))
        logger.warning("Retrying %s in %.1f s after HTTP %d", url, delay, response.status_code)
        sleep(delay)

    # Last try: no retries left, so return whatever comes back or let the error propagate.
    return client.get(url, headers=headers)
