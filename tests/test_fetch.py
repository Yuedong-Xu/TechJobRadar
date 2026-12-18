"""Prove `make fetch` saves every board's raw response, logs it, and survives a failing board."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import respx

from techjobradar import cli
from techjobradar.connectors import CONNECTORS
from techjobradar.connectors.base import FetchResult
from techjobradar.connectors.landing import read_landed
from techjobradar.discovery.probe import NOT_TRIED, Throttle
from techjobradar.ops.runs import new_run_id

FIXTURES = Path(__file__).parent / "fixtures"
GREENHOUSE_JOBS = (FIXTURES / "greenhouse/jobs.json").read_bytes()
LEVER_POSTINGS = (FIXTURES / "lever/postings.json").read_bytes()
ASHBY_JOBS = (FIXTURES / "ashby/job_board.json").read_bytes()


@pytest.fixture(autouse=True)
def contact_email(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test here runs with a fake contact email, never yours."""
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")


def no_sleep(seconds: float) -> None:
    """Stands in for time.sleep, so retries don't really wait."""


def run(tmp_path: Path) -> int:
    """Fetch a two-board watchlist (Acme on Greenhouse, Beta on Lever) into tmp_path."""
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text(
        "companies:\n"
        "  - {name: Acme, source: greenhouse, token: acme}\n"
        "  - {name: Beta, source: lever, token: beta}\n",
        encoding="utf-8",
    )
    return cli.run_fetch(
        watchlist,
        tmp_path / "raw",
        tmp_path / "logs",
        throttle=Throttle(interval=0),
        sleep=no_sleep,
    )


def mock_boards(respx_mock: respx.MockRouter, *, beta_status: int = 200) -> None:
    """Answer Acme with the saved Greenhouse fixture, and Beta with beta_status."""
    respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(200, content=GREENHOUSE_JOBS)
    beta_body = LEVER_POSTINGS if beta_status == 200 else b""
    respx_mock.get(CONNECTORS["lever"].list_url("beta")).respond(beta_status, content=beta_body)


def test_the_run_id_is_the_utc_start_time() -> None:
    toronto = timezone(timedelta(hours=-5))
    assert new_run_id(datetime(2026, 11, 30, 10, 1, 2, tzinfo=toronto)) == "20261130T150102Z"


def test_every_board_is_saved_and_exit_code_is_0_when_all_are_fine(
    tmp_path: Path, respx_mock: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_boards(respx_mock)

    assert run(tmp_path) == 0

    [acme_file] = (tmp_path / "raw" / "greenhouse" / "acme").glob("*.json.gz")
    [beta_file] = (tmp_path / "raw" / "lever" / "beta").glob("*.json.gz")
    acme, beta = read_landed(acme_file), read_landed(beta_file)
    assert (acme["company"], acme["status"], acme["job_count"]) == ("Acme", "success", 3)
    assert acme["payload"] == json.loads(GREENHOUSE_JOBS)  # the API response, untouched
    assert (beta["company"], beta["status"], beta["job_count"]) == ("Beta", "success", 3)
    assert acme["run_id"] == beta["run_id"]
    printed = capsys.readouterr().out
    assert "[  1/2] Acme: success, 3 jobs" in printed
    assert "Done. Boards fetched: 2. Jobs: 6. Needing a look: 0." in printed


def test_one_failing_board_does_not_stop_the_others(
    tmp_path: Path, respx_mock: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    mock_boards(respx_mock, beta_status=500)

    assert run(tmp_path) == 1  # a board needs a look

    [acme_file] = (tmp_path / "raw" / "greenhouse" / "acme").glob("*.json.gz")
    [beta_file] = (tmp_path / "raw" / "lever" / "beta").glob("*.json.gz")
    assert read_landed(acme_file)["status"] == "success"
    beta = read_landed(beta_file)
    assert (beta["status"], beta["error"], beta["payload"]) == ("failed", "HTTP 500", None)
    printed = capsys.readouterr().out
    assert "[  2/2] Beta: failed (HTTP 500)" in printed
    assert "Needs a look: Beta (lever/beta): failed (HTTP 500)" in printed


def test_every_log_line_is_json_and_tagged_with_the_run(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> None:
    mock_boards(respx_mock, beta_status=404)

    run(tmp_path)

    [log_file] = (tmp_path / "logs").glob("fetch-*.jsonl")
    run_id = log_file.name.removeprefix("fetch-").removesuffix(".jsonl")
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert all(line["run_id"] == run_id for line in lines)
    fetched = [line for line in lines if line["message"] == "fetched"]
    assert [(line["company"], line["source"], line["status"]) for line in fetched] == [
        ("Acme", "greenhouse", "success"),
        ("Beta", "lever", "not_found"),
    ]
    assert lines[-1]["message"] == "fetch finished"
    assert (lines[-1]["success"], lines[-1]["not_found"], lines[-1]["jobs"]) == (1, 1, 3)


def test_an_unexpected_error_on_one_board_is_recorded_and_the_run_goes_on(
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    mock_boards(respx_mock)
    real_land = cli.land

    def land_or_fail(result: FetchResult, run_id: str, company: str, raw_dir: Path) -> Path:
        """Stands in for land: fails for Acme as a full disk would, saves the others."""
        if company == "Acme":
            raise OSError("disk full")
        return real_land(result, run_id, company, raw_dir)

    monkeypatch.setattr(cli, "land", land_or_fail)

    assert run(tmp_path) == 1

    assert not (tmp_path / "raw" / "greenhouse").exists()
    assert list((tmp_path / "raw" / "lever" / "beta").glob("*.json.gz"))  # Beta was still saved
    assert "[  1/2] Acme: failed (OSError: disk full)" in capsys.readouterr().out


@pytest.mark.usefixtures("respx_mock")  # any request would fail the test
def test_an_ats_that_answers_429_is_asked_no_more_in_the_run(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> None:
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text(
        "companies:\n"
        "  - {name: Acme, source: workable, token: acme}\n"
        "  - {name: Beta, source: workable, token: beta}\n"
        "  - {name: Gamma, source: greenhouse, token: gamma}\n",
        encoding="utf-8",
    )
    workable = CONNECTORS["workable"]
    respx_mock.get(workable.list_url("acme")).respond(429, headers={"Retry-After": "0"})
    not_asked = respx_mock.get(workable.list_url("beta")).respond(200, json={"jobs": []})
    gamma_url = CONNECTORS["greenhouse"].list_url("gamma")
    respx_mock.get(gamma_url).respond(200, content=GREENHOUSE_JOBS)

    exit_code = cli.run_fetch(
        watchlist,
        tmp_path / "raw",
        tmp_path / "logs",
        throttle=Throttle(interval=0),
        sleep=no_sleep,
    )

    assert exit_code == 1  # two boards failed: they need a look if it goes on
    assert not_asked.call_count == 0
    # Beta is saved as a failed fetch, so the loader closes nothing; other ATSs go on.
    [beta_file] = (tmp_path / "raw" / "workable" / "beta").glob("*.json.gz")
    beta = read_landed(beta_file)
    assert (beta["status"], beta["http_status"], beta["error"]) == ("failed", None, NOT_TRIED)
    [gamma_file] = (tmp_path / "raw" / "greenhouse" / "gamma").glob("*.json.gz")
    assert read_landed(gamma_file)["status"] == "success"


def test_a_missing_watchlist_says_how_to_create_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = cli.main(
        ["fetch", "--watchlist", str(tmp_path / "watchlist.yaml"), "--log-dir", str(tmp_path)]
    )

    assert exit_code == 2
    assert "Create it from watchlist.example.yaml" in capsys.readouterr().err


def test_boards_in_the_auto_watchlist_are_fetched_too(
    tmp_path: Path, respx_mock: respx.MockRouter
) -> None:
    mock_boards(respx_mock)
    gamma = respx_mock.get(CONNECTORS["ashby"].list_url("gamma")).respond(200, content=ASHBY_JOBS)
    (tmp_path / "watchlist.auto.yaml").write_text(
        "companies:\n"
        "  - {name: Beta again, source: lever, token: beta}\n"  # in watchlist.yaml as well
        "  - {name: Gamma, source: ashby, token: gamma}\n",
        encoding="utf-8",
    )

    assert run(tmp_path) == 0

    assert gamma.call_count == 1
    [beta_file] = (tmp_path / "raw" / "lever" / "beta").glob("*.json.gz")  # fetched once
    assert read_landed(beta_file)["company"] == "Beta"  # the hand-written entry wins
