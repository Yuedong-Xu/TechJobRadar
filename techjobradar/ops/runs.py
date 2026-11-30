"""Run IDs: every run of a command gets one, and every file and log line it writes carries it."""

from datetime import UTC, datetime


def new_run_id(now: datetime | None = None) -> str:
    """Return a run ID: the UTC start time, such as "20261130T150102Z". IDs sort by time."""
    return (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
