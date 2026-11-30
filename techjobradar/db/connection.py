"""Open PostgreSQL connections from the DATABASE_URL environment variable."""

import os

import psycopg


def get_database_url() -> str:
    """Return DATABASE_URL, or raise a clear error if it is not set."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Run 'make setup' to create .env, "
            "and run commands through make so .env is loaded."
        )
    return url


def connect(url: str | None = None, *, autocommit: bool = False) -> psycopg.Connection:
    """Open a new connection to url, or to the database named by DATABASE_URL.

    With autocommit=True, every `with conn.transaction():` block is a real transaction of its
    own (BEGIN ... COMMIT); the loader relies on that. Without it, psycopg opens a transaction
    at the first statement, and a later transaction() block becomes only a savepoint inside it.
    """
    return psycopg.connect(url or get_database_url(), autocommit=autocommit)
