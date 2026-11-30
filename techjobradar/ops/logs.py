"""JSON logs: one JSON object per line, carrying run_id, source and company (CLAUDE.md).

Wrap a run in `with json_logging(run_id, stream):`. Inside `with log_context(source=...,
company=...)`, every log line also carries that source and company, including lines from
other modules, such as the HTTP client's retry warnings. To add fields to one line, use
`logger.info("fetched", extra={"jobs": 3})`.
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, TextIO

# The fields set by the innermost log_context block; None outside any block.
_context: ContextVar[dict[str, Any] | None] = ContextVar("log_context", default=None)

# Attributes every log record has. Anything else on a record came from `extra=` or a filter.
_BUILT_IN = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """Format a log record as one line of JSON."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="seconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update({key: value for key, value in vars(record).items() if key not in _BUILT_IN})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


class _AddRunFields(logging.Filter):
    """Tag every record with the run_id and the fields of the current log_context."""

    def __init__(self, run_id: str) -> None:
        super().__init__()
        self.run_id = run_id

    def filter(self, record: logging.LogRecord) -> bool:
        record.run_id = self.run_id
        for key, value in (_context.get() or {}).items():
            if not hasattr(record, key):  # a field passed with extra= wins
                setattr(record, key, value)
        return True


@contextmanager
def json_logging(run_id: str, stream: TextIO | None = None) -> Iterator[None]:
    """Inside the with block, write every INFO-or-higher log record to stream as JSON.

    stream defaults to stderr. Every line is tagged with run_id. The previous logging
    setup comes back when the block ends.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(_AddRunFields(run_id))
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    try:
        yield
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)


@contextmanager
def log_context(**fields: Any) -> Iterator[None]:
    """Add fields, such as source and company, to every log line inside the with block."""
    token = _context.set({**(_context.get() or {}), **fields})
    try:
        yield
    finally:
        _context.reset(token)
