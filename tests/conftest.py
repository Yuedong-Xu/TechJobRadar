"""Fixtures shared by every test file. pytest loads this file automatically."""

from collections.abc import Iterator

import httpx
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from techjobradar.db.connection import get_database_url
from techjobradar.db.migrate import run_migrations

# Every table tests may write to. The db fixture empties them before each test.
TABLES = ("ops.alerts_sent", "core.jobs", "core.companies")


@pytest.fixture(autouse=True)
def no_real_telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide your real Telegram settings from every test.

    `make test` exports .env, which holds your bot token and chat id once alerts are set up.
    Without them, no test can message your real chat, even one that forgets to fake Telegram.
    A test that needs settings sets fake ones itself.
    """
    monkeypatch.delenv("TJR_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TJR_TELEGRAM_CHAT_ID", raising=False)


@pytest.fixture
def client() -> Iterator[httpx.Client]:
    """A plain httpx client. respx answers its requests, so nothing reaches the network."""
    with httpx.Client() as new_client:
        yield new_client


@pytest.fixture(scope="session")
def test_database_url() -> Iterator[str]:
    """Create a throwaway database next to yours, migrate it, and drop it after the tests.

    It is named after the database in DATABASE_URL plus "_test" (techjobradar_test), so tests
    that write or delete rows never touch your real data. It is created only when a test asks
    for it, so tests that don't need PostgreSQL run without it.
    """
    real_url = get_database_url()
    name = f"{conninfo_to_dict(real_url)['dbname']}_test"
    # CREATE DATABASE can't run inside a transaction, hence autocommit.
    with psycopg.connect(real_url, autocommit=True) as admin:
        _drop_database(admin, name)  # left over if an earlier test run was killed
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(real_url, dbname=name)
    run_migrations(database_url=url)
    yield url
    with psycopg.connect(real_url, autocommit=True) as admin:
        _drop_database(admin, name)


@pytest.fixture
def db(test_database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[psycopg.Connection]:
    """Give a test empty tables: a connection to the test database, with DATABASE_URL set to it.

    Setting DATABASE_URL means code under test that opens its own connection, such as the
    load command, reaches the test database too, never yours.
    """
    if not conninfo_to_dict(test_database_url)["dbname"].endswith("_test"):
        raise RuntimeError("refusing to empty tables in a database whose name doesn't end in _test")
    monkeypatch.setenv("DATABASE_URL", test_database_url)
    tables = sql.SQL(", ").join(sql.Identifier(*table.split(".")) for table in TABLES)
    with psycopg.connect(test_database_url, autocommit=True) as conn:
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY").format(tables))
        yield conn


def _drop_database(admin: psycopg.Connection, name: str) -> None:
    """Drop a database if it exists, closing any connections still open to it."""
    admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
