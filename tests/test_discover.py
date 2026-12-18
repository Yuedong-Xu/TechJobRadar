"""Prove the pieces of `make discover`: the candidates file, and whole runs end to end."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
import yaml

from techjobradar.cli import main, run_discover
from techjobradar.config import AutoApproveRules, Problem, Seed, load_watchlist
from techjobradar.connectors import CONNECTORS
from techjobradar.discovery.approval import judge
from techjobradar.discovery.probe import Board, SeedReport, Throttle
from techjobradar.discovery.progress import PROBED_NAME, RECHECK_AFTER_DAYS, save_probed
from techjobradar.discovery.report import candidates_text

FIXTURES = Path(__file__).parent / "fixtures"
STARTED = datetime(2026, 11, 29, 21, 30, tzinfo=UTC)
SOURCES = ["seeds.yaml: 3 seeds"]
RULES = AutoApproveRules(min_canada_postings=1, allow_guessed_tokens=False)
LIST_URL = "https://lists.example.test/listings.json"
YC_URL = "https://lists.example.test/hiring.json"


def board(source: str, token: str) -> Board:
    """Return a found board with made-up review hints."""
    return Board(source, token, jobs=5, canada_jobs=2, locations=["Toronto, ON"], board_name=None)


def no_sleep(seconds: float) -> None:
    """Stands in for time.sleep, so retries don't really wait."""


def test_boards_to_review_can_be_pasted_into_the_watchlist(tmp_path: Path) -> None:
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
    candidates = judge(reports, RULES, watched=set())  # guessed from names: all need review
    text = candidates_text(reports, candidates, [], started=STARTED, sources=SOURCES)

    # Copy the lines to review, comments and all, the way a person would.
    section = text.split("\nneeds_review:\n", 1)[1].split("\n\n", 1)[0]
    pasted = [line for line in section.splitlines() if line.startswith("  - ")]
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
    workday_note = "careers_url is on workday, which isn't supported yet"
    reports = [
        SeedReport(Seed(group="banks", name="Acme Bank"), note=workday_note),
        SeedReport(Seed(group="tech", name="Nobody"), tried=["greenhouse/nobody", "lever/nobody"]),
        SeedReport(Seed(group="tech", name="Flaky"), errors=["greenhouse/flaky: HTTP 500"]),
    ]
    problems = [Problem("group tech, entry 9", True, "put the name in quotes")]

    data = yaml.safe_load(candidates_text(reports, [], problems, started=STARTED, sources=SOURCES))

    for section in ("auto_approved", "needs_review", "no_canada_jobs", "already_watched"):
        assert data[section] == []
    assert data["ignored"] == []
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


# --- Whole runs, against a small world of mocked servers ---

LISTINGS = [
    {"company_name": "Beta", "url": "https://jobs.ashbyhq.com/beta/1"},
    {"company_name": "Gamma", "url": "https://jobs.ashbyhq.com/gamma/2"},
    {"company_name": "Watched Co", "url": "https://jobs.lever.co/watched/3"},
    {"company_name": "Big Bank", "url": "https://bigbank.wd3.myworkdayjobs.com/careers"},
]
CANADIAN_GREENHOUSE = {
    "jobs": [{"company_name": "Acme", "location": {"name": "Toronto, ON"}}],
    "meta": {"total": 1},
}
CANADIAN_ASHBY = {"apiVersion": "1", "jobs": [{"location": "Toronto"}, {"location": "Remote"}]}


def write_settings(tmp_path: Path, ignored: str = "[]") -> None:
    """Write a discovery.yaml that reads one test list and a test yc-oss list.

    ignored is the ignore list, as YAML.
    """
    (tmp_path / "discovery.yaml").write_text(
        "auto_approve: {min_canada_postings: 1, allow_guessed_tokens: false}\n"
        f"ignored_boards: {ignored}\n"
        f"simplify_lists: [{{name: test-list, url: '{LIST_URL}'}}]\n"
        f"yc_oss: {{name: test-yc, url: '{YC_URL}', regions: [Canada]}}\n",
        encoding="utf-8",
    )


def small_world(tmp_path: Path, respx_mock: respx.MockRouter) -> list[respx.Route]:
    """Write a small world's config files, mock its servers, and return the board routes.

    Acme is guessed from a name and has a job in Canada; Beta comes from a list and has one
    too; Gamma (the Ashby fixture) has none; Watched Co is in the watchlist already.
    """
    write_settings(tmp_path)
    (tmp_path / "seeds.yaml").write_text(
        "seeds:\n  tech:\n    - Acme\n    - Nobody\n", encoding="utf-8"
    )
    (tmp_path / "watchlist.yaml").write_text(
        "companies:\n  - {name: Watched Co, source: lever, token: watched}\n", encoding="utf-8"
    )
    respx_mock.get(LIST_URL).respond(200, json=LISTINGS)
    respx_mock.get(YC_URL).respond(200, json=[{"name": "Nobody", "regions": ["Canada"]}])
    gamma_jobs = (FIXTURES / "ashby/job_board.json").read_bytes()
    routes = [
        respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(
            200, json=CANADIAN_GREENHOUSE
        ),
        respx_mock.get(CONNECTORS["ashby"].list_url("beta")).respond(200, json=CANADIAN_ASHBY),
        respx_mock.get(CONNECTORS["ashby"].list_url("gamma")).respond(200, content=gamma_jobs),
    ]
    for source in ("lever", "ashby"):  # Workable boards come from links only
        routes.append(respx_mock.get(CONNECTORS[source].list_url("acme")).respond(404))
    for source in CONNECTORS:
        routes.append(respx_mock.get(CONNECTORS[source].list_url("nobody")).respond(404))
    # No route for lever/watched: it is watched already, and a request for it would fail.
    return routes


def discover(tmp_path: Path) -> int:
    """Run discovery in the small world, keeping everything inside tmp_path."""
    return run_discover(
        tmp_path / "seeds.yaml",
        tmp_path / "out",
        seed_links_path=tmp_path / "no_links.txt",
        discovery_path=tmp_path / "discovery.yaml",
        watchlist_path=tmp_path / "watchlist.yaml",
        throttle=Throttle(interval=0),
        sleep=no_sleep,
    )


def test_a_whole_discovery_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    small_world(tmp_path, respx_mock)

    exit_code = discover(tmp_path)

    assert exit_code == 0
    [candidates] = (tmp_path / "out").glob("candidates-*.yaml")
    data = yaml.safe_load(candidates.read_text(encoding="utf-8"))
    assert data["auto_approved"] == [{"name": "Beta", "source": "ashby", "token": "beta"}]
    assert data["needs_review"] == [{"name": "Acme", "source": "greenhouse", "token": "acme"}]
    assert data["no_canada_jobs"] == [{"name": "Gamma", "source": "ashby", "token": "gamma"}]
    assert [item["name"] for item in data["not_found"]] == ["Nobody"]
    auto, problems = load_watchlist(tmp_path / "watchlist.auto.yaml")
    assert problems == []
    assert [(b.name, b.source, b.token) for b in auto] == [("Beta", "ashby", "beta")]
    printed = capsys.readouterr().out
    assert "test-list (downloaded): 3 boards; links to systems we don't fetch: workday 1" in printed
    assert "test-yc (downloaded): 1 companies in Canada, of 1" in printed
    # Nobody is in seeds.yaml and in yc-oss: probed once.
    assert "after merging: 4 to probe; 1 merged as duplicates; 1 already watched" in printed
    assert "[1/4] Acme: found greenhouse/acme (1 jobs, 1 in Canada)" in printed
    assert "[2/4] Nobody: no board" in printed
    assert "[3/4] Beta: found ashby/beta (2 jobs, 1 in Canada)" in printed
    assert "Done. Boards found: 3: 1 auto-approved, 1 to review, 1 without jobs in" in printed


def test_an_ignored_board_is_listed_but_never_tracked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    small_world(tmp_path, respx_mock)
    # Beta passes every rule (a link from the list, a job in Canada). Its token is written in
    # capitals to show that the ignore list matches tokens in any case.
    write_settings(tmp_path, ignored="[{name: Beta, source: ashby, token: BETA, reason: agency}]")

    exit_code = discover(tmp_path)

    assert exit_code == 0
    [candidates] = (tmp_path / "out").glob("candidates-*.yaml")
    data = yaml.safe_load(candidates.read_text(encoding="utf-8"))
    assert data["auto_approved"] == []
    assert data["ignored"] == [{"name": "Beta", "source": "ashby", "token": "beta"}]
    auto, problems = load_watchlist(tmp_path / "watchlist.auto.yaml")
    assert (auto, problems) == ([], [])
    assert "0 already watched, 1 ignored." in capsys.readouterr().out


def test_a_second_run_probes_nothing_again_and_writes_the_same_watchlist(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    board_routes = small_world(tmp_path, respx_mock)
    discover(tmp_path)
    first_watchlist = (tmp_path / "watchlist.auto.yaml").read_text(encoding="utf-8")
    calls = [route.call_count for route in board_routes]

    exit_code = discover(tmp_path)

    assert exit_code == 0
    assert [route.call_count for route in board_routes] == calls  # no board probed again
    assert (tmp_path / "watchlist.auto.yaml").read_text(encoding="utf-8") == first_watchlist
    assert "probed in the last 30 days: 4; to probe now: 0" in capsys.readouterr().out


DELTA_URL = CONNECTORS["ashby"].list_url("delta")


def track_delta(tmp_path: Path) -> None:
    """Put Delta in the auto watchlist, as an earlier run approved it. No source names it now,
    as when SimplifyJobs removes a company's postings from its list."""
    (tmp_path / "watchlist.auto.yaml").write_text(
        "companies:\n  - {name: Delta, source: ashby, token: delta}\n", encoding="utf-8"
    )


def candidates_of(tmp_path: Path) -> str:
    """Return the text of the one candidates file the run wrote."""
    [candidates] = (tmp_path / "out").glob("candidates-*.yaml")
    return candidates.read_text(encoding="utf-8")


def tracked(tmp_path: Path) -> list[str]:
    """Return the names in the auto watchlist the run wrote."""
    boards, problems = load_watchlist(tmp_path / "watchlist.auto.yaml")
    assert problems == []
    return [board.name for board in boards]


def test_a_tracked_board_that_no_source_names_stays_tracked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    small_world(tmp_path, respx_mock)
    track_delta(tmp_path)
    respx_mock.get(DELTA_URL).respond(200, json=CANADIAN_ASHBY)  # it still passes the rules

    exit_code = discover(tmp_path)

    assert exit_code == 0
    assert tracked(tmp_path) == ["Beta", "Delta"]
    # It is listed under its own group, so a reader sees which boards no other source names.
    assert "  # watchlist-auto\n  - {name: Delta, source: ashby, token: delta}" in candidates_of(
        tmp_path
    )
    printed = capsys.readouterr().out
    assert "watchlist.auto.yaml: 1 boards tracked by rule" in printed
    assert "after merging: 5 to probe; 1 merged as duplicates; 1 already watched" in printed


@pytest.mark.parametrize(
    ("response", "ignored", "section"),
    [
        (
            httpx.Response(200, content=(FIXTURES / "ashby/job_board.json").read_bytes()),
            "[]",
            "no_canada_jobs",
        ),
        (httpx.Response(404), "[]", "not_found"),
        (
            httpx.Response(200, json=CANADIAN_ASHBY),
            "[{name: Delta, source: ashby, token: delta, reason: a test}]",
            "ignored",
        ),
    ],
    ids=["no jobs in Canada any more", "board gone", "on the ignore list"],
)
def test_a_tracked_board_leaves_when_a_complete_check_says_so(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    response: httpx.Response,
    ignored: str,
    section: str,
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    small_world(tmp_path, respx_mock)
    write_settings(tmp_path, ignored=ignored)
    track_delta(tmp_path)
    respx_mock.get(DELTA_URL).mock(return_value=response)

    exit_code = discover(tmp_path)

    assert exit_code == 0
    assert tracked(tmp_path) == ["Beta"]
    data = yaml.safe_load(candidates_of(tmp_path))
    assert "Delta" in [item["name"] for item in data[section]]


def test_a_failed_check_keeps_a_tracked_board(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    small_world(tmp_path, respx_mock)
    track_delta(tmp_path)
    # Delta's last probe found a job in Canada, too long ago to reuse: it is checked again,
    # and the check fails.
    approved = SeedReport(
        Seed.model_validate(
            {"group": "test-list", "name": "Delta", "careers_url": "https://jobs.ashbyhq.com/delta"}
        ),
        boards=[board("ashby", "delta")],
        tried=["ashby/delta"],
    )
    long_ago = datetime.now(UTC) - timedelta(days=RECHECK_AFTER_DAYS + 1)
    save_probed(tmp_path / "out" / PROBED_NAME, "board:ashby:delta", approved, probed_at=long_ago)
    respx_mock.get(DELTA_URL).respond(500)

    exit_code = discover(tmp_path)

    assert exit_code == 1  # the failure still shows
    assert tracked(tmp_path) == ["Beta", "Delta"]
    data = yaml.safe_load(candidates_of(tmp_path))
    assert {"name": "Delta", "source": "ashby", "token": "delta"} in data["auto_approved"]
    assert [item["name"] for item in data["check_again"]] == ["Delta"]
    assert "until then each keeps its last complete check" in capsys.readouterr().out


def test_a_list_that_cant_be_downloaded_is_reported_and_the_run_goes_on(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    write_settings(tmp_path)
    (tmp_path / "seeds.yaml").write_text("seeds:\n  tech:\n    - Nobody\n", encoding="utf-8")
    respx_mock.get(LIST_URL).respond(404)
    respx_mock.get(YC_URL).respond(200, json=[])
    for source in CONNECTORS:
        respx_mock.get(CONNECTORS[source].list_url("nobody")).respond(404)

    exit_code = discover(tmp_path)  # there is no watchlist in tmp_path: nothing is watched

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
