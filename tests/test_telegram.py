"""Prove alert messages are written and sent the way Telegram's Bot API expects, and that the
bot token never shows up in an error, a repr or a log line.

respx answers every request, so nothing reaches Telegram.
"""

import json
import logging
from datetime import UTC, datetime

import httpx
import pytest
import respx

from techjobradar.alerts.rules import OpenJob
from techjobradar.alerts.telegram import (
    MAX_MESSAGE_LENGTH,
    TelegramChat,
    TelegramError,
    bot_token,
    bot_username,
    build_messages,
    recent_chats,
    send_message,
    telegram_length,
)

TOKEN = "123456:SECRET-token"
CHAT = TelegramChat(token=TOKEN, chat_id="42")
SEND_URL = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
UPDATES_URL = f"https://api.telegram.org/bot{TOKEN}/getUpdates"


def open_job(
    job_id: int = 1,
    title: str = "Software Engineer Intern",
    *,
    company: str = "Acme",
    location: str | None = "Toronto, ON",
    url: str | None = "https://jobs.example.com/1",
) -> OpenJob:
    """An open posting in Toronto, posted on 2026-11-28."""
    return OpenJob(
        job_id=job_id,
        company=company,
        title=title,
        location=location,
        url=url,
        posted_at=datetime(2026, 11, 28, 15, 0, tzinfo=UTC),
        in_canada=True,
        in_ontario=True,
        remote=False,
    )


# Writing messages.


def test_one_posting_is_a_linked_title_and_a_line_of_details() -> None:
    [message] = build_messages([open_job(7)])

    assert message.job_ids == (7,)
    assert message.text == (
        "<b>TechJobRadar</b>: 1 new posting\n"
        "\n"
        '<a href="https://jobs.example.com/1">Software Engineer Intern</a>\n'
        "Acme · Toronto, ON · posted 2026-11-28"
    )


def test_html_characters_are_escaped() -> None:
    job = open_job(
        title="C++ & <Rust> Intern",
        company="AT&T",
        url='https://jobs.example.com/?a=1&b="2"',
        location=None,
    )

    [message] = build_messages([job])

    # Telegram refuses a message with a bare <, > or &, and a quote would end the href early.
    assert '<a href="https://jobs.example.com/?a=1&amp;b=&quot;2&quot;">' in message.text
    assert "C++ &amp; &lt;Rust&gt; Intern</a>\nAT&amp;T · posted" in message.text


@pytest.mark.parametrize(
    "url", [None, "javascript:alert(1)", "jobs.example.com/1", "https://x.com/" + "a" * 2000]
)
def test_a_title_without_a_usable_link_is_plain_text(url: str | None) -> None:
    [message] = build_messages([open_job(url=url)])

    assert "<a " not in message.text
    assert "\nSoftware Engineer Intern\nAcme" in message.text


def test_many_postings_are_split_into_numbered_messages_under_the_limit() -> None:
    # Emoji count twice in UTF-16, the stricter way to count.
    jobs = [
        open_job(n, f"🚀 Software Engineer Intern {n}", url=f"https://x.com/{'a' * 80}/{n}")
        for n in range(1, 301)
    ]

    messages = build_messages(jobs)

    assert len(messages) > 1
    assert all(telegram_length(m.text) <= MAX_MESSAGE_LENGTH for m in messages)
    # Every posting once, in the order given.
    assert [job_id for m in messages for job_id in m.job_ids] == list(range(1, 301))
    count = len(messages)
    assert [m.text.split("\n", 1)[0] for m in messages] == [
        f"<b>TechJobRadar</b>: 300 new postings ({n}/{count})" for n in range(1, count + 1)
    ]


def test_even_a_huge_posting_fits_in_one_message() -> None:
    job = open_job(title="&" * 10_000, company="C" * 10_000, location="L" * 10_000)

    [message] = build_messages([job])

    assert telegram_length(message.text) <= MAX_MESSAGE_LENGTH
    assert "&amp;" * 149 + "…</a>" in message.text  # cut to 150 characters, then escaped


def test_no_postings_make_no_messages() -> None:
    assert build_messages([]) == []


def test_telegram_length_counts_utf16_units() -> None:
    assert telegram_length("abc") == 3
    assert telegram_length("é") == 1
    assert telegram_length("🚀") == 2


# Sending.


def test_a_message_is_sent_as_html_without_link_previews(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    route = respx_mock.post(SEND_URL).respond(json={"ok": True, "result": {"message_id": 1}})

    send_message(client, CHAT, "<b>Hi</b>")

    assert json.loads(route.calls.last.request.content) == {
        "chat_id": "42",
        "text": "<b>Hi</b>",
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},
    }


def test_a_refused_message_raises_with_telegrams_reason(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post(SEND_URL).respond(
        400, json={"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}
    )

    with pytest.raises(TelegramError, match="HTTP 400, Bad Request: chat not found") as caught:
        send_message(client, CHAT, "Hi")

    assert "SECRET" not in str(caught.value)


def test_an_unreachable_telegram_raises_without_the_url(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post(SEND_URL).mock(side_effect=httpx.ConnectTimeout("timed out"))

    with pytest.raises(TelegramError, match="couldn't reach Telegram") as caught:
        send_message(client, CHAT, "Hi")

    assert "SECRET" not in str(caught.value)
    assert caught.value.__suppress_context__  # httpx's error, which holds the URL, is hidden


def test_an_answer_that_is_not_json_raises(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    respx_mock.post(SEND_URL).respond(502, text="<html>Bad Gateway</html>")

    with pytest.raises(TelegramError, match="HTTP 502, not JSON"):
        send_message(client, CHAT, "Hi")


def test_sending_logs_nothing_with_the_token(
    client: httpx.Client, respx_mock: respx.MockRouter, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)  # what our JSON logs record
    respx_mock.post(SEND_URL).respond(json={"ok": True, "result": {}})

    send_message(client, CHAT, "Hi")

    assert "SECRET" not in caplog.text
    assert logging.getLogger("httpx").level == logging.NOTSET  # quieted only during the call


# Settings and setup.


def test_chat_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", f" {TOKEN} ")
    monkeypatch.setenv("TJR_TELEGRAM_CHAT_ID", "42")

    chat = TelegramChat.from_env()

    assert chat == CHAT
    assert "SECRET" not in repr(chat)


@pytest.mark.parametrize(
    ("settings", "missing"),
    [
        ({"TJR_TELEGRAM_CHAT_ID": "42"}, "TJR_TELEGRAM_BOT_TOKEN is not set"),
        ({"TJR_TELEGRAM_BOT_TOKEN": TOKEN}, "TJR_TELEGRAM_CHAT_ID is not set"),
        ({"TJR_TELEGRAM_BOT_TOKEN": " ", "TJR_TELEGRAM_CHAT_ID": "42"}, "BOT_TOKEN is not set"),
    ],
)
def test_missing_chat_settings_say_what_to_do(
    monkeypatch: pytest.MonkeyPatch, settings: dict[str, str], missing: str
) -> None:
    monkeypatch.delenv("TJR_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TJR_TELEGRAM_CHAT_ID", raising=False)
    for name, value in settings.items():
        monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match=missing):
        TelegramChat.from_env()


def test_the_bot_token_alone_is_enough_to_find_the_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TJR_TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.delenv("TJR_TELEGRAM_CHAT_ID", raising=False)

    assert bot_token() == TOKEN


def test_recent_chats_lists_each_chat_once(
    client: httpx.Client, respx_mock: respx.MockRouter
) -> None:
    me = {"id": 42, "type": "private", "first_name": "Ada", "last_name": "L", "username": "ada"}
    friend = {"id": 7, "type": "private", "first_name": "Bo"}
    updates = [
        {"update_id": 1, "message": {"message_id": 1, "chat": me, "text": "hi"}},
        {"update_id": 2, "message": {"message_id": 2, "chat": me, "text": "again"}},
        {"update_id": 3, "message": {"message_id": 3, "chat": friend, "text": "yo"}},
        {"update_id": 4, "edited_message": {"message_id": 1, "chat": me}},  # not a message
    ]
    respx_mock.post(UPDATES_URL).respond(json={"ok": True, "result": updates})

    assert recent_chats(client, TOKEN) == [("42", "Ada L (@ada)"), ("7", "Bo")]


def test_bot_username_comes_from_get_me(client: httpx.Client, respx_mock: respx.MockRouter) -> None:
    me = {"id": 1, "is_bot": True, "first_name": "Radar", "username": "radar_bot"}
    respx_mock.post(f"https://api.telegram.org/bot{TOKEN}/getMe").respond(
        json={"ok": True, "result": me}
    )

    assert bot_username(client, TOKEN) == "radar_bot"
