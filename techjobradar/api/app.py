"""The dashboard's API: read-only JSON for the Jobs, Market and Health pages (PLAN.md Step 8).

Run it locally with `make api`; FastAPI writes the API's documentation itself, at
http://localhost:8000/docs. Each endpoint opens its own read-only connection (get_conn), calls
one function in queries.py, and returns its result in a pydantic model. The models are the
API's contract: FastAPI checks every response against them and publishes them in /docs.

Only what the dashboard shows leaves the database: never a description (CLAUDE.md rule 6).
"""

from collections.abc import Iterator
from datetime import datetime
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI
from pydantic import BaseModel

from techjobradar.api import queries
from techjobradar.db.connection import connect

app = FastAPI(
    title="TechJobRadar API",
    description="Read-only JSON for the TechJobRadar dashboard, from the mart views.",
    version="1.0",
)


def get_conn() -> Iterator[psycopg.Connection]:
    """Give one request a read-only connection, closed when the request ends.

    FastAPI calls this for every endpoint that asks for a Conn (dependency injection), and runs
    the code after `yield` once the response is ready. Tests can swap it out the same way.
    """
    with connect(autocommit=True, read_only=True) as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


class Board(BaseModel):
    """One tracked job board and what its latest fetch found (mart.board_health)."""

    board_id: int
    name: str
    source: str
    board_token: str
    last_status: str | None
    last_fetched_at: datetime | None
    empty_since: datetime | None
    open_postings: int
    health: str


class Health(BaseModel):
    """The Health page: every board, problems first, and how many boards have each label."""

    latest_fetch: datetime | None
    counts: dict[str, int]
    boards: list[Board]


@app.get("/api/health")
def get_health(conn: Conn) -> Health:
    """Every board's latest fetch, labelled ok, empty, suspicious_empty, not_found, failed,
    stale or unknown (docs/metrics.md, migration 0011)."""
    return Health(**queries.health(conn))
