"""Read values out of raw API JSON safely: a missing key or an unexpected type gives None or an
empty result instead of an exception, so one odd job can't break a whole board.
"""

from typing import Any


def get_path(value: Any, *keys: str) -> Any:
    """Follow keys into nested dicts; return None as soon as one is missing."""
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def dicts(value: Any) -> list[dict[str, Any]]:
    """Return the dicts in a list; anything else, such as None, gives an empty list."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def strings(values: list[Any]) -> tuple[str, ...]:
    """Return the non-empty strings among values, stripped, in order."""
    return tuple(value.strip() for value in values if isinstance(value, str) and value.strip())


def clean_text(value: Any) -> str | None:
    """Return text with whitespace runs collapsed to one space; None if it's empty or not text.

    NUL characters are removed: PostgreSQL text can't store them, so one would fail the load.
    """
    if not isinstance(value, str):
        return None
    return " ".join(value.replace("\x00", "").split()) or None
