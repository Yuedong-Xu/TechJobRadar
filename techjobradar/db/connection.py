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


def connect() -> psycopg.Connection:
    """Open a new connection to the database named by DATABASE_URL."""
    return psycopg.connect(get_database_url())
