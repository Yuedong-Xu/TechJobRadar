"""Prove the code can reach the database, that migrations are idempotent, and that tests run
in their own database."""

import psycopg

from techjobradar.db.connection import connect
from techjobradar.db.migrate import run_migrations


def test_can_connect() -> None:
    with connect() as conn:  # your real database, read only
        assert conn.execute("SELECT 1").fetchone() == (1,)


def test_tests_use_their_own_database(db: psycopg.Connection) -> None:
    assert db.info.dbname.endswith("_test")


def test_migrations_create_the_schemas(db: psycopg.Connection) -> None:
    rows = db.execute("SELECT schema_name FROM information_schema.schemata").fetchall()
    assert {"ops", "core"} <= {row[0] for row in rows}


def test_a_second_run_applies_nothing(db: psycopg.Connection, test_database_url: str) -> None:
    query = "SELECT filename, applied_at FROM public.schema_migrations ORDER BY filename"
    before = db.execute(query).fetchall()

    assert run_migrations(database_url=test_database_url) == []
    assert db.execute(query).fetchall() == before
