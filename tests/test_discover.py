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
SOURCES = ["seeds.yaml: 3 seeds"]
LIST_URL = "https://lists.example.test/listings.json"
YC_URL = "https://lists.example.test/hiring.json"


def discovery_settings(tmp_path: Path) -> Path:
    """Write a discovery.yaml that reads one test list and a test yc-oss list."""
    path = tmp_path / "discovery.yaml"
    path.write_text(
        "auto_approve: {min_canada_postings: 1, allow_guessed_tokens: false}\n"
        f"simplify_lists: [{{name: test-list, url: '{LIST_URL}'}}]\n"
        f"yc_oss: {{name: test-yc, url: '{YC_URL}', regions: [Canada]}}\n",
        encoding="utf-8",
    )
    return path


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
    text = candidates_text(reports, [], started=STARTED, sources=SOURCES)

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

    data = yaml.safe_load(candidates_text(reports, problems, started=STARTED, sources=SOURCES))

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
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text(
        "companies:\n  - {name: Watched Co, source: lever, token: watched}\n", encoding="utf-8"
    )
    listings = [
        {"company_name": "Beta", "url": "https://jobs.ashbyhq.com/beta/1"},
        {"company_name": "Watched Co", "url": "https://jobs.lever.co/watched/2"},
        {"company_name": "Big Bank", "url": "https://bigbank.wd3.myworkdayjobs.com/careers"},
    ]
    respx_mock.get(LIST_URL).respond(200, json=listings)
    respx_mock.get(YC_URL).respond(200, json=[{"name": "Nobody", "regions": ["Canada"]}])
    greenhouse_jobs = (FIXTURES / "greenhouse/jobs.json").read_bytes()
    respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(200, content=greenhouse_jobs)
    for source in ("lever", "ashby"):
        respx_mock.get(CONNECTORS[source].list_url("acme")).respond(404)
    for source in CONNECTORS:
        respx_mock.get(CONNECTORS[source].list_url("nobody")).respond(404)
    ashby_jobs = (FIXTURES / "ashby/job_board.json").read_bytes()
    respx_mock.get(CONNECTORS["ashby"].list_url("beta")).respond(200, content=ashby_jobs)
    # No route for lever/watched: it is watched already, and a request for it would fail.

    exit_code = run_discover(
        seeds,
        tmp_path / "out",
        seed_links_path=tmp_path / "no_links.txt",
        discovery_path=discovery_settings(tmp_path),
        watchlist_path=watchlist,
        lists_dir=tmp_path / "lists",
        throttle=Throttle(interval=0),
        sleep=no_sleep,
    )

    assert exit_code == 0
    [candidates] = (tmp_path / "out").glob("candidates-*.yaml")
    data = yaml.safe_load(candidates.read_text(encoding="utf-8"))
    assert data["found"] == [
        {"name": "Acme", "source": "greenhouse", "token": "acme"},
        {"name": "Beta", "source": "ashby", "token": "beta"},
    ]
    assert [item["name"] for item in data["not_found"]] == ["Nobody"]
    printed = capsys.readouterr().out
    assert "test-list (downloaded): 2 boards; links to systems we don't fetch: workday 1" in printed
    assert "test-yc (downloaded): 1 companies in Canada, of 1" in printed
    # Nobody is in seeds.yaml and in yc-oss: probed once.
    assert "after merging: 3 to probe; 1 merged as duplicates; 1 already watched" in printed
    assert "[1/3] Acme: found greenhouse/acme (3 jobs, 0 in Canada)" in printed
    assert "[2/3] Nobody: no board" in printed
    assert "[3/3] Beta: found ashby/beta (2 jobs" in printed
    assert "Done. Seeds with a board: 2 of 3. Boards found: 2." in printed


def test_a_list_that_cant_be_downloaded_is_reported_and_the_run_goes_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    seeds = tmp_path / "seeds.yaml"
    seeds.write_text("seeds:\n  tech:\n    - Nobody\n", encoding="utf-8")
    respx_mock.get(LIST_URL).respond(404)
    respx_mock.get(YC_URL).respond(200, json=[])
    for source in CONNECTORS:
        respx_mock.get(CONNECTORS[source].list_url("nobody")).respond(404)

    exit_code = run_discover(
        seeds,
        tmp_path / "out",
        seed_links_path=tmp_path / "no_links.txt",
        discovery_path=discovery_settings(tmp_path),
        watchlist_path=tmp_path / "no_watchlist.yaml",
        lists_dir=tmp_path / "lists",
        throttle=Throttle(interval=0),
        sleep=no_sleep,
    )

    assert exit_code == 1  # so a scheduler notices
    printed = capsys.readouterr().out
    assert "test-list (download failed: HTTP 404; no copy to use)" in printed
    assert "[1/1] Nobody: no board" in printed
    assert "A list couldn't be downloaded this time" in printed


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
