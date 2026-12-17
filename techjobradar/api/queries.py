"""The SQL behind each API endpoint: plain functions that take a connection and return data.

They read only the mart views (sql/migrations/0008-0011), never core.* directly: mart is the
API's interface to the database, so the tables can change without touching this file. Every
query is parameterised (CLAUDE.md conventions). Keeping SQL here and HTTP in app.py means the
queries can be tested without a web server.
"""

from typing import Any

import psycopg
from psycopg.rows import dict_row

# Every label mart.board_health can give, problems first: the order the Health page lists them.
HEALTH_ORDER = ("failed", "not_found", "suspicious_empty", "stale", "unknown", "empty", "ok")

# array_position finds a label's place in HEALTH_ORDER, so boards sort problems first, then
# by name. The order is passed as a parameter, so it lives in one place, here.
BOARDS = """
    SELECT board_id, name, source, board_token, last_status, last_fetched_at, empty_since,
           open_postings, health
    FROM mart.board_health
    ORDER BY array_position(%(order)s::text[], health), lower(name), board_id
"""


def health(conn: psycopg.Connection) -> dict[str, Any]:
    """Return every board's health, how many boards have each label, and the newest fetch.

    counts lists every label, zeros included, so the page never has to guess a missing one.
    """
    with conn.cursor(row_factory=dict_row) as cursor:
        boards = cursor.execute(BOARDS, {"order": list(HEALTH_ORDER)}).fetchall()
    counts = dict.fromkeys(HEALTH_ORDER, 0)
    for board in boards:
        counts[board["health"]] += 1
    fetched = [board["last_fetched_at"] for board in boards if board["last_fetched_at"]]
    return {"latest_fetch": max(fetched, default=None), "counts": counts, "boards": boards}
