"""Apply sql/migrations/*.sql to the database in filename order, each file exactly once.

Every applied file is recorded in public.schema_migrations, so running this again
applies only the files that are new since the last run. Run it with `make db-migrate`.
"""

from pathlib import Path

import psycopg

from techjobradar.db.connection import get_database_url

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "sql" / "migrations"

# Lives in public, not ops, because it must exist before any migration has run.
CREATE_TRACKING_TABLE = """
    CREATE TABLE IF NOT EXISTS public.schema_migrations (
        filename   text        PRIMARY KEY,
        applied_at timestamptz NOT NULL DEFAULT now()
    )
"""


def pending_migrations(on_disk: list[Path], applied: set[str]) -> list[Path]:
    """Return the files in on_disk that are not applied yet, in the order to apply them.

    on_disk: every .sql file in the migrations folder, in no particular order.
    applied: filenames already recorded in public.schema_migrations.
    """

    result = []
    for path in on_disk:
        if path.name not in applied:
            result.append(path)
    return sorted(result, key=lambda p: p.name)


def run_migrations(
    migrations_dir: Path = MIGRATIONS_DIR, database_url: str | None = None
) -> list[str]:
    """Apply every pending migration and return the filenames applied in this run.

    database_url defaults to DATABASE_URL; the tests pass their own test database.
    Each file runs in its own transaction together with its tracking row,
    so a failing file leaves no partial changes and is not recorded.
    """
    with psycopg.connect(database_url or get_database_url(), autocommit=True) as conn:
        conn.execute(CREATE_TRACKING_TABLE)
        rows = conn.execute("SELECT filename FROM public.schema_migrations").fetchall()
        applied = {row[0] for row in rows}
        on_disk = list(migrations_dir.glob("*.sql"))

        applied_now: list[str] = []
        for path in pending_migrations(on_disk, applied):
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO public.schema_migrations (filename) VALUES (%s)",
                    (path.name,),
                )
            applied_now.append(path.name)
    return applied_now


def main() -> None:
    """Entry point for `python -m techjobradar.db.migrate`."""
    applied_now = run_migrations()
    if not applied_now:
        print("No pending migrations.")
    for name in applied_now:
        print(f"Applied {name}")


if __name__ == "__main__":
    main()
