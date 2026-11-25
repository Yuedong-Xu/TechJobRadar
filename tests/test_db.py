"""Prove the code can reach the local database and that migrations are idempotent."""

from collections.abc import Iterator

import psycopg
import pytest

from techjobradar.db.connection import connect
from techjobradar.db.migrate import run_migrations


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    """Open a database connection for one test and close it afterwards."""
    with connect() as connection:
        yield connection


def test_can_connect(conn: psycopg.Connection) -> None:
    assert conn.execute("SELECT 1").fetchone() == (1,)


def test_migrations_create_ops_schema(conn: psycopg.Connection) -> None:
    run_migrations()
    rows = conn.execute("SELECT schema_name FROM information_schema.schemata").fetchall()
    schemas = {row[0] for row in rows}
    assert "ops" in schemas


def test_second_run_applies_nothing(conn: psycopg.Connection) -> None:
    run_migrations()
    query = "SELECT filename, applied_at FROM public.schema_migrations ORDER BY filename"
    before = conn.execute(query).fetchall()

    assert run_migrations() == []
    assert conn.execute(query).fetchall() == before
