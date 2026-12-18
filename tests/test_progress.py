"""Prove the probe history lets a run resume, and lets later runs skip what is known."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from techjobradar.config import Seed
from techjobradar.discovery.probe import Board, SeedReport, guessed_ats
from techjobradar.discovery.progress import (
    RECHECK_AFTER_DAYS,
    load_last_complete,
    load_probed,
    save_probed,
)

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def on_every_ats(token: str) -> list[str]:
    """What a probe by name tries: the token on every ATS that names are tried on."""
    return [f"{source}/{token}" for source in guessed_ats()]


FOUND = SeedReport(
    Seed.model_validate(
        {
            "group": "simplify-newgrad",
            "name": "Beta",
            "careers_url": "https://jobs.ashbyhq.com/beta",
        }
    ),
    boards=[Board("ashby", "beta", jobs=2, canada_jobs=1, locations=["Toronto"], board_name=None)],
    tried=["ashby/beta"],
)


def test_a_saved_probe_reads_back_the_same(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"

    save_probed(path, "board:ashby:beta", FOUND, probed_at=NOW)

    assert load_probed(path, now=NOW) == {"board:ashby:beta": FOUND}


def test_the_latest_probe_of_a_seed_wins(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    nothing = SeedReport(Seed(group="g", name="Acme"), tried=on_every_ats("acme"))
    found = SeedReport(
        Seed(group="g", name="Acme"), boards=FOUND.boards, tried=on_every_ats("acme")
    )

    save_probed(path, "name:acme", nothing, probed_at=NOW - timedelta(days=2))
    save_probed(path, "name:acme", found, probed_at=NOW - timedelta(days=1))

    assert load_probed(path, now=NOW) == {"name:acme": found}


def test_failed_and_old_probes_are_probed_again(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    failed = SeedReport(Seed(group="g", name="Flaky"), errors=["greenhouse/flaky: HTTP 500"])

    save_probed(path, "name:flaky", failed, probed_at=NOW)
    old = NOW - timedelta(days=RECHECK_AFTER_DAYS + 1)
    save_probed(path, "board:ashby:beta", FOUND, probed_at=old)

    assert load_probed(path, now=NOW) == {}


def test_a_seed_probed_by_name_before_an_ats_was_added_is_probed_again(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    # As if Ashby had been added after this probe: it never looked there.
    before = SeedReport(Seed(group="g", name="Acme"), tried=["greenhouse/acme", "lever/acme"])
    since = SeedReport(Seed(group="g", name="Beta"), tried=on_every_ats("beta"))

    save_probed(path, "name:acme", before, probed_at=NOW)
    save_probed(path, "name:beta", since, probed_at=NOW)

    assert load_probed(path, now=NOW) == {"name:beta": since}


def test_a_links_only_ats_added_since_needs_no_new_probe(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    # The real history's 140 name seeds were tried on these three before Workable was added.
    # Workable boards come from links only, so these probes are complete.
    before_workable = SeedReport(
        Seed(group="g", name="Acme"), tried=["greenhouse/acme", "lever/acme", "ashby/acme"]
    )

    save_probed(path, "name:acme", before_workable, probed_at=NOW)

    assert load_probed(path, now=NOW) == {"name:acme": before_workable}


def test_a_board_link_or_a_note_needs_no_other_ats(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    # FOUND links to an Ashby board, so it tried that board alone. Neither seed below tried
    # anything: there is nothing to try for them on any ATS.
    workday = SeedReport(
        Seed.model_validate(
            {
                "group": "banks",
                "name": "Acme Bank",
                "careers_url": "https://acmebank.wd3.myworkdayjobs.com/External",
            }
        ),
        note="careers_url is on workday, which isn't supported yet",
    )
    no_token = SeedReport(Seed(group="g", name="!!!"), note="no token can be made from this name")

    save_probed(path, "board:ashby:beta", FOUND, probed_at=NOW)
    save_probed(path, "name:acme bank", workday, probed_at=NOW)
    save_probed(path, "name:!!!", no_token, probed_at=NOW)

    assert load_probed(path, now=NOW) == {
        "board:ashby:beta": FOUND,
        "name:acme bank": workday,
        "name:!!!": no_token,
    }


def test_a_line_cut_short_by_a_stopped_run_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    save_probed(path, "board:ashby:beta", FOUND, probed_at=NOW)
    with path.open("a", encoding="utf-8") as file:
        file.write('{"key": "name:half", "probed_')

    assert load_probed(path, now=NOW) == {"board:ashby:beta": FOUND}


def test_without_a_history_nothing_is_reused(tmp_path: Path) -> None:
    assert load_probed(tmp_path / "probed.jsonl", now=NOW) == {}
    assert load_last_complete(tmp_path / "probed.jsonl") == {}


def test_a_failed_probe_leaves_the_last_complete_one_standing(tmp_path: Path) -> None:
    path = tmp_path / "probed.jsonl"
    failed = SeedReport(FOUND.seed, tried=["ashby/beta"], errors=["ashby/beta: HTTP 500"])
    older = SeedReport(FOUND.seed, tried=["ashby/beta"])  # it found no board back then
    never_complete = SeedReport(Seed(group="g", name="Flaky"), errors=["lever/flaky: HTTP 500"])

    # Beta: complete a year ago, complete again 40 days ago (too old to reuse), failed today.
    save_probed(path, "board:ashby:beta", older, probed_at=NOW - timedelta(days=365))
    save_probed(path, "board:ashby:beta", FOUND, probed_at=NOW - timedelta(days=40))
    save_probed(path, "board:ashby:beta", failed, probed_at=NOW)
    save_probed(path, "name:flaky", never_complete, probed_at=NOW)

    # Both seeds are probed again, but until then Beta's latest complete probe stands, however
    # old it is; Flaky never had a complete probe, so it has nothing to fall back on.
    assert load_probed(path, now=NOW) == {}
    assert load_last_complete(path) == {"board:ashby:beta": FOUND}
