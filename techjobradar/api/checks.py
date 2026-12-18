"""The hand-written check of the Market numbers (sql/check_counts.sql), as code that can run it.

`make check-counts` runs the file with psql on the laptop. The tests and the api Lambda (on
RDS, which the laptop can't reach) run it through these functions, so every copy of the check
is the same file.
"""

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
    """Run every check and return {name: its rows}, each row a list, ready for JSON."""
    return {
        name: [list(row) for row in conn.execute(query).fetchall()]
        for name, query in read_checks(path).items()
    }
