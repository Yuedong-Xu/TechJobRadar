"""Prove the pieces of `make discover`: the candidates file, and a whole run end to end."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
import respx
import yaml

from techjobradar.cli import main, run_discover
from techjobradar.config import Problem, Seed, load_watchlist
from techjobradar.connectors import CONNECTORS
from techjobradar.discovery.probe import Board, SeedReport, Throttle
from techjobradar.discovery.report import candidates_text

FIXTURES = Path(__file__).parent / "fixtures"
STARTED = datetime(2026, 11, 29, 21, 30, tzinfo=UTC)
SEEDS_PATH = Path("config/seeds.yaml")


def board(source: str, token: str) -> Board:
    """Return a found board with made-up review hints."""
    return Board(source, token, jobs=5, canada_jobs=2, locations=["Toronto, ON"], board_name=None)


def no_sleep(seconds: float) -> None:
    """Stands in for time.sleep, so retries don't really wait."""


def test_found_lines_can_be_pasted_into_the_watchlist(tmp_path: Path) -> None:
    reports = [
        SeedReport(
            Seed(group="pensions", name="Ontario Teachers' Pension Plan"),
            boards=[board("greenhouse", "otpp")],
        ),
        SeedReport(
            Seed(group="tech", name="Café Ünïcode"),
            boards=[board("lever", "cafe"), board("ashby", "cafe")],
        ),
        SeedReport(Seed(group="tech", name="Nobody"), tried=["greenhouse/nobody"]),
    ]
    text = candidates_text(reports, [], started=STARTED, seeds_path=SEEDS_PATH)

    # Copy the found lines, comments and all, the way a person would.
    found_section = text.split("\nfound:\n", 1)[1].split("\n\n", 1)[0]
    pasted = [line for line in found_section.splitlines() if line.startswith("  - ")]
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text("companies:\n" + "\n".join(pasted) + "\n", encoding="utf-8")
    boards, problems = load_watchlist(watchlist)

    assert problems == []
    assert [(b.name, b.source, b.token) for b in boards] == [
        ("Ontario Teachers' Pension Plan", "greenhouse", "otpp"),
        ("Café Ünïcode", "lever", "cafe"),
        ("Café Ünïcode", "ashby", "cafe"),
    ]


def test_seeds_without_a_board_and_failed_checks_are_listed() -> None:
    workday_note = "careers_url is a workday site, which isn't supported yet"
    reports = [
        SeedReport(Seed(group="banks", name="Acme Bank"), note=workday_note),
        SeedReport(Seed(group="tech", name="Nobody"), tried=["greenhouse/nobody", "lever/nobody"]),
        SeedReport(Seed(group="tech", name="Flaky"), errors=["greenhouse/flaky: HTTP 500"]),
    ]
    problems = [Problem("group tech, entry 9", True, "put the name in quotes")]

    data = yaml.safe_load(
        candidates_text(reports, problems, started=STARTED, seeds_path=SEEDS_PATH)
    )

    assert data["found"] == []
    assert data["not_found"] == [
        {"name": "Acme Bank", "group": "banks", "reason": workday_note},
        {
            "name": "Nobody",
            "group": "tech",
            "reason": "no board found; tried greenhouse/nobody, lever/nobody",
        },
    ]
    assert data["check_again"] == [
        {"name": "Flaky", "group": "tech", "errors": ["greenhouse/flaky: HTTP 500"]}
    ]
    assert data["skipped_seeds"] == [
        {"where": "group tech, entry 9", "reason": "put the name in quotes"}
    ]


def test_a_whole_discovery_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    seeds = tmp_path / "seeds.yaml"
    seeds.write_text("seeds:\n  tech:\n    - Acme\n    - Nobody\n", encoding="utf-8")
    jobs = (FIXTURES / "greenhouse/jobs.json").read_bytes()
    respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(200, content=jobs)
    for source in ("lever", "ashby"):
        respx_mock.get(CONNECTORS[source].list_url("acme")).respond(404)
    for source in CONNECTORS:
        respx_mock.get(CONNECTORS[source].list_url("nobody")).respond(404)

    exit_code = run_discover(seeds, tmp_path / "out", throttle=Throttle(interval=0), sleep=no_sleep)

    assert exit_code == 0
    [candidates] = (tmp_path / "out").glob("candidates-*.yaml")
    data = yaml.safe_load(candidates.read_text(encoding="utf-8"))
    assert data["found"] == [{"name": "Acme", "source": "greenhouse", "token": "acme"}]
    assert [item["name"] for item in data["not_found"]] == ["Nobody"]
    printed = capsys.readouterr().out
    assert "[  1/2] Acme: found greenhouse/acme (3 jobs, 0 in Canada)" in printed
    assert "[  2/2] Nobody: no board" in printed
    assert "Done. Companies with a board: 1 of 2. Boards found: 1." in printed


@pytest.mark.usefixtures("respx_mock")  # any request would fail the test
def test_without_a_contact_email_discover_stops_before_any_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("TJR_CONTACT_EMAIL", raising=False)
    seeds = tmp_path / "seeds.yaml"
    seeds.write_text("seeds:\n  tech:\n    - Acme\n", encoding="utf-8")

    exit_code = main(["discover", "--seeds", str(seeds), "--out-dir", str(tmp_path / "out")])

    assert exit_code == 2
    assert "TJR_CONTACT_EMAIL is not set" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()
