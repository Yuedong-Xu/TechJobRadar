"""Prove `make load` loads every landed file once, in run order, and reports what needs a look;
and that `make run` fetches, then loads (with alerts: tests/test_alert_command.py)."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
import respx

from techjobradar import cli
from techjobradar.alerts.outbox import LocalOutbox
from techjobradar.connectors import CONNECTORS
from techjobradar.connectors.base import FetchResult
from techjobradar.connectors.landing import land
from techjobradar.discovery.probe import Throttle
from techjobradar.ops.runs import new_run_id

T0 = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
GREENHOUSE_JOBS = (Path(__file__).parent / "fixtures/greenhouse/jobs.json").read_bytes()


def land_acme(raw_dir: Path, job_ids: list[int], *, hour: int) -> None:
    """Save a fetch of Acme's Greenhouse board, as `make fetch` does, `hour` hours after T0."""
    jobs = [{"id": number, "title": "Data Engineer"} for number in job_ids]
    fetched_at = T0 + timedelta(hours=hour)
    result = FetchResult(
        source="greenhouse",
        token="acme",
        url=CONNECTORS["greenhouse"].list_url("acme"),
        status="success" if jobs else "empty",
        http_status=200,
        job_count=len(jobs),
        payload={"jobs": jobs, "meta": {"total": len(jobs)}},
        error=None,
        fetched_at=fetched_at,
    )
    land(result, new_run_id(fetched_at), "Acme", raw_dir)


def states(db: psycopg.Connection) -> list[tuple[str, str, int]]:
    """Return (id, status, missed runs) for every stored posting."""
    query = "SELECT source_job_id, status, missed_runs FROM core.jobs ORDER BY job_id"
    return db.execute(query).fetchall()


def test_load_takes_files_in_run_order_and_each_only_once(
    tmp_path: Path, db: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    land_acme(tmp_path / "raw", [1], hour=1)  # saved first, but it's the later run
    land_acme(tmp_path / "raw", [1, 2], hour=0)

    assert cli.run_load(tmp_path / "raw", tmp_path / "logs") == 0

    # Hour 0, then hour 1: job 2 was seen, then missed once. The other order would skip hour 0.
    assert states(db) == [("1", "open", 0), ("2", "open", 1)]
    assert "Done. Files loaded: 2. New: 2." in capsys.readouterr().out

    assert cli.run_load(tmp_path / "raw", tmp_path / "logs") == 0
    assert "Nothing to load" in capsys.readouterr().out


def test_a_suspicious_empty_board_needs_a_look(
    tmp_path: Path, db: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    land_acme(tmp_path / "raw", [1, 2, 3, 4, 5], hour=0)
    land_acme(tmp_path / "raw", [], hour=1)

    assert cli.run_load(tmp_path / "raw", tmp_path / "logs") == 1

    assert "Needs a look: Acme (greenhouse): suspicious empty" in capsys.readouterr().out
    assert {status for _, status, _ in states(db)} == {"open"}


def test_a_broken_file_is_reported_and_tried_again_next_time(
    tmp_path: Path, db: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    land_acme(tmp_path / "raw", [1], hour=0)
    broken = tmp_path / "raw" / "greenhouse" / "beta" / f"{new_run_id(T0)}.json.gz"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"not gzip")

    assert cli.run_load(tmp_path / "raw", tmp_path / "logs") == 1

    printed = capsys.readouterr().out
    assert "beta" in printed and "could not load (BadGzipFile" in printed
    assert states(db) == [("1", "open", 0)]  # Acme was loaded all the same
    assert cli.run_load(tmp_path / "raw", tmp_path / "logs") == 1  # still pending


def test_every_load_log_line_is_json_and_tagged(tmp_path: Path, db: psycopg.Connection) -> None:
    land_acme(tmp_path / "raw", [1], hour=0)

    cli.run_load(tmp_path / "raw", tmp_path / "logs")

    [log_file] = (tmp_path / "logs").glob("load-*.jsonl")
    assert log_file.name == f"load-{new_run_id(T0)}.jsonl"
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert all(line["run_id"] == new_run_id(T0) for line in lines)
    loaded = [line for line in lines if line["message"] == "loaded"]
    assert [(line["source"], line["company"], line["new"]) for line in loaded] == [
        ("greenhouse", "Acme", 1)
    ]


def test_run_fetches_then_loads_and_skips_alerts_without_rules(
    tmp_path: Path,
    db: psycopg.Connection,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text(
        "companies:\n  - {name: Acme, source: greenhouse, token: acme}\n", encoding="utf-8"
    )
    respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(200, content=GREENHOUSE_JOBS)

    exit_code = cli.run_cycle(
        watchlist,
        tmp_path / "raw",
        tmp_path / "logs",
        tmp_path / "alerts.yaml",  # not there: alerts are skipped
        outbox=LocalOutbox(tmp_path / "outbox"),
        throttle=Throttle(interval=0),
        sleep=lambda seconds: None,
    )

    assert exit_code == 0
    assert [status for _, status, _ in states(db)] == ["open"] * 3  # the fixture's 3 jobs
    assert "Alerts skipped: " in capsys.readouterr().out
