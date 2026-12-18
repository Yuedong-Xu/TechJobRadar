"""The hand-written check of the Market numbers (sql/check_counts.sql), as code that can run it.

`make check-counts` runs the file with psql on the laptop. The tests and the api Lambda (on
RDS, which the laptop can't reach) run it through these functions, so every copy of the check
is the same file.
"""

from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

CHECKS_FILE = Path(__file__).resolve().parents[2] / "sql" / "check_counts.sql"


def read_checks(path: Path = CHECKS_FILE) -> dict[str, str]:
    """Return {name: query} for every query that starts with a "-- check: <name>" line."""
    checks: dict[str, str] = {}
    name = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("-- check: "):
            name = line.removeprefix("-- check: ").strip()
            checks[name] = ""
        elif name is not None:
            checks[name] += line + "\n"
    return checks


def run_checks(conn: psycopg.Connection, path: Path = CHECKS_FILE) -> dict[str, list[list[Any]]]:
    """Run every check and return {name: its rows}, each row a list, ready for JSON.

    PostgreSQL's numeric comes back as Decimal, which json.dumps refuses; a median such as
    25.75 becomes a float. (The first run on RDS with intern pay crashed on exactly that.)
    """
    return {
        name: [[_json_ready(value) for value in row] for row in conn.execute(query).fetchall()]
        for name, query in read_checks(path).items()
    }


def _json_ready(value: Any) -> Any:
    """Return value as JSON can hold it: a Decimal becomes a float, anything else stays."""
    return float(value) if isinstance(value, Decimal) else value
