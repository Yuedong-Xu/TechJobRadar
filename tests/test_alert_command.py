"""Prove `make alert` sends each matching posting once, records it, and retries what failed;
that `make alert-preview` sends nothing; and that `make run` sends alerts after loading.

Postings go into the test database through the real loader (the db fixture). respx plays
Telegram with a fake token and chat (the telegram fixture), so nothing reaches Telegram.
The outbox is a folder in tmp_path, never data/outbox/.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
import respx

from techjobradar import cli
from techjobradar.alerts.outbox import LocalOutbox
from techjobradar.connectors import CONNECTORS
from techjobradar.discovery.probe import Throttle
from techjobradar.load.loader import load_envelope
from techjobradar.ops.runs import new_run_id

T0 = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)
TOKEN = "123456:SECRET-token"
API = f"https://api.telegram.org/bot{TOKEN}"
OK = {"ok": True, "result": {"message_id": 1}}
ME = {
    "ok": True,
    "result": {"id": 1, "is_bot": True, "first_name": "Radar", "username": "radar_bot"},
}

# Co-op and intern software roles in Ontario or remote for Canada, like config/alerts.yaml.
RULES = """\
roles: [software engineer, software engineering]
levels: [intern, co-op]
exclude: [senior]
places: {canada: false, ontario: true, remote_canada: true, remote_anywhere: false}
"""


def job(
    number: int, title: str = "Software Engineer Intern", location: str = "Toronto, ON"
) -> dict[str, Any]:
    """A Greenhouse job as the API returns it, with the fields alerts use."""
    return {
        "id": number,
        "title": title,
        "location": {"name": location},
        "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{number}",
        "first_published": "2026-11-28T10:00:00-05:00",
    }


def load(db: psycopg.Connection, jobs: list[dict[str, Any]], *, hour: int = 0) -> None:
    """Load one fetch of Acme's Greenhouse board, `hour` hours after T0, as `make load` does."""
    fetched_at = T0 + timedelta(hours=hour)
    load_envelope(
        db,
        {
            "run_id": new_run_id(fetched_at),
            "company": "Acme",
            "source": "greenhouse",
            "token": "acme",
            "url": CONNECTORS["greenhouse"].list_url("acme"),
            "fetched_at": fetched_at.isoformat(),
            "status": "success" if jobs else "empty",
            "http_status": 200,
            "job_count": len(jobs),
            "error": None,
            "payload": {"jobs": jobs, "meta": {"total": len(jobs)}},
        },
    )


@pytest.fixture
def rules(tmp_path: Path) -> Path:
    """An alerts file holding RULES."""
    path = tmp_path / "alerts.yaml"
    path.write_text(RULES, encoding="utf-8")
    return path


@pytest.fixture
def telegram(respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch) -> respx.Route:
    """A fake Telegram that accepts every message. The route records what it received."""
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TJR_TELEGRAM_CHAT_ID", "42")
    return respx_mock.post(f"{API}/sendMessage").respond(json=OK)


def alert(rules: Path, tmp_path: Path, *, preview: bool = False) -> int:
    """Run `make alert`, or `make alert-preview`, without waiting between messages."""
    return cli.run_alert(
        rules, tmp_path / "logs", outbox=outbox(tmp_path), preview=preview, sleep=lambda s: None
    )


def outbox(tmp_path: Path) -> LocalOutbox:
    """The test's outbox: a folder in tmp_path."""
    return LocalOutbox(tmp_path / "outbox")


def texts(route: respx.Route) -> list[str]:
    """Return the text of every message sent to the fake Telegram, failed ones included."""
    return [json.loads(call.request.content)["text"] for call in route.calls]


def job_ids(text: str) -> list[int]:
    """Return the ids of the postings a message links to, in order."""
    return [int(number) for number in re.findall(r'acme/jobs/(\d+)"', text)]


def recorded(db: psycopg.Connection) -> list[tuple[Any, ...]]:
    """Return every row of ops.alerts_sent: (job_id, channel, sent_at)."""
    return db.execute("SELECT * FROM ops.alerts_sent ORDER BY job_id").fetchall()


def recorded_ids(db: psycopg.Connection) -> list[int]:
    """Return the board ids of the postings recorded as sent, as job() numbers them.

    Not core.jobs.job_id: an upsert that ends as an update still uses up an identity number,
    so job_id has gaps and doesn't follow the job() numbers.
    """
    query = (
        "SELECT j.source_job_id FROM ops.alerts_sent AS a JOIN core.jobs AS j USING (job_id)"
        " ORDER BY j.source_job_id::int"
    )
    return [int(row[0]) for row in db.execute(query).fetchall()]


def test_matching_postings_are_sent_and_recorded(
    db: psycopg.Connection, rules: Path, tmp_path: Path, telegram: respx.Route
) -> None:
    load(
        db,
        [
            job(1),  # matches: Toronto
            job(2, "Senior Software Engineer"),  # excluded, and no level
            job(3, location="Vancouver, BC"),  # neither Ontario nor remote
            job(4, location="Remote - Canada"),  # matches: remote for Canada
            job(5, "Marketing Intern"),  # not a software role
        ],
    )

    assert alert(rules, tmp_path) == 0

    [text] = texts(telegram)
    assert text.startswith("<b>TechJobRadar</b>: 2 new postings\n")
    assert job_ids(text) == [1, 4]
    assert recorded_ids(db) == [1, 4]
    assert {channel for _, channel, _ in recorded(db)} == {"telegram"}


def test_a_second_run_sends_nothing_and_changes_nothing(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load(db, [job(1)])
    alert(rules, tmp_path)
    before = recorded(db)

    assert alert(rules, tmp_path) == 0

    assert telegram.call_count == 1  # the first run's message only
    assert recorded(db) == before  # sent_at included
    assert "Alerts: no new matching postings." in capsys.readouterr().out


def test_only_postings_not_sent_yet_are_sent(
    db: psycopg.Connection, rules: Path, tmp_path: Path, telegram: respx.Route
) -> None:
    load(db, [job(1)], hour=0)
    alert(rules, tmp_path)
    load(db, [job(1), job(2)], hour=1)  # job 2 is new

    alert(rules, tmp_path)

    assert [job_ids(text) for text in texts(telegram)] == [[1], [2]]
    assert recorded_ids(db) == [1, 2]


def test_a_failed_message_stays_in_the_outbox_and_is_sent_next_run(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load(db, [job(n) for n in range(1, 41)])  # 40 postings: more than one message
    too_many = {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 5"}
    telegram.side_effect = [httpx.Response(200, json=OK), httpx.Response(429, json=too_many)]

    assert alert(rules, tmp_path) == 1

    first, failed = texts(telegram)
    assert recorded_ids(db) == list(range(1, 41))  # all recorded when queued
    [waiting] = outbox(tmp_path).pending()
    assert waiting.message.text == failed
    assert "Needs a look: message 2/2 wasn't sent" in capsys.readouterr().out

    telegram.side_effect = None  # Telegram works again
    assert alert(rules, tmp_path) == 0  # nothing new, but the outbox is delivered

    [retry] = texts(telegram)[2:]
    assert retry == failed  # exactly the message that failed
    assert outbox(tmp_path).pending() == []
    assert "Alerts: no new matching postings." in capsys.readouterr().out


def test_sent_messages_leave_the_outbox(
    db: psycopg.Connection, rules: Path, tmp_path: Path, telegram: respx.Route
) -> None:
    load(db, [job(1)])

    alert(rules, tmp_path)

    assert outbox(tmp_path).pending() == []
    assert len(list((tmp_path / "outbox" / "sent").glob("*.json"))) == 1


def test_an_outbox_failure_records_and_sends_nothing(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load(db, [job(1)])
    (tmp_path / "outbox").write_text("a file where the folder should be", encoding="utf-8")

    assert alert(rules, tmp_path) == 1

    assert recorded(db) == []  # rolled back, so the next run queues the posting again
    assert telegram.call_count == 0
    assert "Needs a look: the new postings weren't queued" in capsys.readouterr().out


def test_a_posting_closed_and_reopened_is_not_sent_again(
    db: psycopg.Connection, rules: Path, tmp_path: Path, telegram: respx.Route
) -> None:
    load(db, [job(1), job(2)], hour=0)
    alert(rules, tmp_path)
    load(db, [job(2)], hour=1)
    load(db, [job(2)], hour=2)  # job 1 closes after two misses
    load(db, [job(1), job(2)], hour=3)  # and comes back

    alert(rules, tmp_path)

    assert telegram.call_count == 1  # CLAUDE.md rule 4: at most once per posting


def test_a_posting_that_closed_before_any_run_is_not_sent(
    db: psycopg.Connection, rules: Path, tmp_path: Path, telegram: respx.Route
) -> None:
    load(db, [job(1), job(2)], hour=0)
    load(db, [job(2)], hour=1)
    load(db, [job(2)], hour=2)  # job 1 closes

    alert(rules, tmp_path)

    assert recorded_ids(db) == [2]


def test_postings_loaded_before_the_location_columns_wait(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load(db, [job(1)])
    # As after migration 0003, before a load sees it again.
    db.execute("UPDATE core.jobs SET in_canada = NULL, in_ontario = NULL, remote = NULL")

    assert alert(rules, tmp_path) == 0

    assert telegram.call_count == 0
    assert "alerts skip 1 open posting(s) loaded before" in capsys.readouterr().out


def test_preview_sends_and_records_nothing(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    respx_mock: respx.MockRouter,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # No Telegram settings and no fake Telegram: any request would fail this test.
    load(db, [job(1)])

    assert alert(rules, tmp_path, preview=True) == 0

    printed = capsys.readouterr().out
    assert "<b>TechJobRadar</b>: 1 new posting\n" in printed
    assert "Nothing was sent or recorded." in printed
    assert recorded(db) == []
    assert not (tmp_path / "logs").exists()
    assert not (tmp_path / "outbox").exists()


def test_alerts_need_telegram_settings(db: psycopg.Connection, rules: Path, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="TJR_TELEGRAM_CHAT_ID is not set"):
        alert(rules, tmp_path)


def test_the_alert_log_is_json_and_never_holds_the_token(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    capsys: pytest.CaptureFixture[str],
) -> None:
    load(db, [job(1)])

    alert(rules, tmp_path)

    [log_file] = (tmp_path / "logs").glob("alert-*.jsonl")
    log_text = log_file.read_text(encoding="utf-8")
    lines = [json.loads(line) for line in log_text.splitlines()]
    run_id = log_file.name.removeprefix("alert-").removesuffix(".jsonl")
    assert all(line["run_id"] == run_id for line in lines)
    sent = [(line["part"], line["postings"]) for line in lines if line["message"] == "alert sent"]
    assert sent == [(1, 1)]
    assert "SECRET" not in log_text
    assert "SECRET" not in capsys.readouterr().out


def test_run_sends_alerts_after_loading(
    db: psycopg.Connection,
    rules: Path,
    tmp_path: Path,
    telegram: respx.Route,
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    watchlist = tmp_path / "watchlist.yaml"
    watchlist.write_text(
        "companies:\n  - {name: Acme, source: greenhouse, token: acme}\n", encoding="utf-8"
    )
    board = {"jobs": [job(1)], "meta": {"total": 1}}
    respx_mock.get(CONNECTORS["greenhouse"].list_url("acme")).respond(json=board)

    exit_code = cli.run_cycle(
        watchlist,
        tmp_path / "raw",
        tmp_path / "logs",
        rules,
        outbox=outbox(tmp_path),
        throttle=Throttle(interval=0),
        sleep=lambda seconds: None,
    )

    assert exit_code == 0
    assert [job_ids(text) for text in texts(telegram)] == [[1]]


# Finding the chat id.


def test_telegram_chat_id_prints_the_bot_and_who_messaged_it(
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", TOKEN)
    chat = {"id": 42, "type": "private", "first_name": "Ada", "username": "ada"}
    update = {"update_id": 1, "message": {"message_id": 1, "chat": chat, "text": "/start"}}
    respx_mock.post(f"{API}/getMe").respond(json=ME)
    respx_mock.post(f"{API}/getUpdates").respond(json={"ok": True, "result": [update]})

    assert cli.run_telegram_chat_id() == 0

    printed = capsys.readouterr().out
    assert "Your bot: @radar_bot (https://t.me/radar_bot)" in printed
    assert "chat id 42: Ada (@ada)" in printed


def test_telegram_chat_id_without_messages_links_to_the_bot(
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", TOKEN)
    respx_mock.post(f"{API}/getMe").respond(json=ME)
    respx_mock.post(f"{API}/getUpdates").respond(json={"ok": True, "result": []})

    assert cli.run_telegram_chat_id() == 1

    assert "No messages yet. Open https://t.me/radar_bot, press Start" in capsys.readouterr().out


def test_a_wrong_token_is_reported_without_a_traceback_or_the_token(
    respx_mock: respx.MockRouter,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", TOKEN)
    unauthorized = {"ok": False, "error_code": 401, "description": "Unauthorized"}
    respx_mock.post(f"{API}/getMe").respond(401, json=unauthorized)

    assert cli.main(["telegram-chat-id"]) == 2

    errors = capsys.readouterr().err
    assert "error: getMe: HTTP 401, Unauthorized. If Telegram says Unauthorized" in errors
    assert "no quotes or spaces" in errors
    assert "SECRET" not in errors
