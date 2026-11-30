"""Prove raw files are saved compressed, complete, untouched, and never overwritten."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from techjobradar.connectors.base import FetchResult
from techjobradar.connectors.landing import land, read_landed

FIXTURES = Path(__file__).parent / "fixtures"
RUN_ID = "20261129T150102Z"
FETCHED_AT = datetime(2026, 11, 29, 15, 1, 3, tzinfo=UTC)


def success() -> FetchResult:
    """A successful Greenhouse fetch, built from the saved fixture."""
    payload = json.loads((FIXTURES / "greenhouse/jobs.json").read_text(encoding="utf-8"))
    return FetchResult(
        source="greenhouse",
        token="discord",
        url="https://boards-api.greenhouse.io/v1/boards/discord/jobs",
        status="success",
        http_status=200,
        job_count=3,
        payload=payload,
        error=None,
        fetched_at=FETCHED_AT,
    )


def test_land_saves_a_compressed_envelope(tmp_path: Path) -> None:
    result = success()

    path = land(result, RUN_ID, "Discord", raw_dir=tmp_path)

    assert path == tmp_path / "greenhouse" / "discord" / f"{RUN_ID}.json.gz"
    assert path.read_bytes()[:2] == b"\x1f\x8b"  # every gzip file starts with these bytes
    saved = read_landed(path)
    assert saved == {
        "run_id": RUN_ID,
        "company": "Discord",
        "source": "greenhouse",
        "token": "discord",
        "url": "https://boards-api.greenhouse.io/v1/boards/discord/jobs",
        "fetched_at": "2026-11-29T15:01:03+00:00",
        "status": "success",
        "http_status": 200,
        "job_count": 3,
        "error": None,
        "payload": result.payload,  # exactly what the API returned
    }


def test_a_failed_fetch_is_saved_without_a_payload(tmp_path: Path) -> None:
    failed = FetchResult(
        source="lever",
        token="acme",
        url="https://api.lever.co/v0/postings/acme?mode=json",
        status="failed",
        http_status=None,
        job_count=None,
        payload=None,
        error="ConnectError: no route",
        fetched_at=FETCHED_AT,
    )

    saved = read_landed(land(failed, RUN_ID, "Acme", raw_dir=tmp_path))

    assert saved["status"] == "failed"
    assert saved["error"] == "ConnectError: no route"
    assert saved["payload"] is None


def test_raw_files_are_never_overwritten(tmp_path: Path) -> None:
    land(success(), RUN_ID, "Discord", raw_dir=tmp_path)

    with pytest.raises(FileExistsError):
        land(success(), RUN_ID, "Discord", raw_dir=tmp_path)

    land(success(), "20261129T160102Z", "Discord", raw_dir=tmp_path)  # a later run
    assert len(list((tmp_path / "greenhouse" / "discord").iterdir())) == 2
