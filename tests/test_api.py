"""Prove the API returns what the mart views hold, and can't write to the database.

FastAPI's TestClient calls the app in-process, without a server or network. The db fixture
points DATABASE_URL at the throwaway test database, so the API reads the rows each test adds.
"""

from collections.abc import Iterator
from datetime import timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from techjobradar.api.app import app
from techjobradar.db.connection import connect
from tests.test_mart import T0, add_board, add_job, set_fetch


@pytest.fixture
def api(db: psycopg.Connection) -> Iterator[TestClient]:
    """A client for the app, reading the test database."""
    with TestClient(app) as client:
        yield client


def test_the_api_connection_refuses_writes(db: psycopg.Connection) -> None:
    with connect(autocommit=True, read_only=True) as conn:
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            conn.execute(
                "INSERT INTO core.companies (source, board_token, name) VALUES ('a', 'b', 'c')"
            )


def test_health_lists_problem_boards_first(api: TestClient, db: psycopg.Connection) -> None:
    ok, broken, gone = add_board(db, "Alpha"), add_board(db, "Zeta"), add_board(db, "Mu")
    set_fetch(db, ok, "success", hours=5)
    set_fetch(db, broken, "failed", hours=5)
    set_fetch(db, gone, "not_found", hours=5)
    add_job(db, ok, 1)

    body = api.get("/api/health").json()

    assert [(b["name"], b["health"]) for b in body["boards"]] == [
        ("Zeta", "failed"),
        ("Mu", "not_found"),
        ("Alpha", "ok"),
    ]
    assert body["boards"][2]["open_postings"] == 1
    assert body["latest_fetch"] == (T0 + timedelta(hours=5)).isoformat().replace("+00:00", "Z")


def test_health_counts_every_label_zeros_included(api: TestClient, db: psycopg.Connection) -> None:
    set_fetch(db, add_board(db), "success")

    counts = api.get("/api/health").json()["counts"]

    assert counts == {
        "failed": 0,
        "not_found": 0,
        "suspicious_empty": 0,
        "stale": 0,
        "unknown": 0,
        "empty": 0,
        "ok": 1,
    }


def test_health_on_an_empty_database(api: TestClient) -> None:
    body = api.get("/api/health").json()

    assert body["boards"] == []
    assert body["latest_fetch"] is None


def test_the_api_documents_itself(api: TestClient) -> None:
    paths = api.get("/openapi.json").json()["paths"]

    assert "/api/health" in paths
