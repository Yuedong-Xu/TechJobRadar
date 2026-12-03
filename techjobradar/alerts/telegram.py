"""Write alert messages for Telegram and send them through the Bot API (docs/alerts.md).

Checked against the Bot API docs (https://core.telegram.org/bots/api, Bot API 10.5,
November 2026) and the bot FAQ (https://core.telegram.org/bots/faq):
- sendMessage takes JSON. Its text is "1-4096 characters after entities parsing".
- With parse_mode HTML, every <, > and & that isn't part of a tag must be escaped.
- Every response is JSON with a Boolean "ok"; when it is false, "description" says why.
- The FAQ asks bots not to send more than one message per second to the same chat.

The bot token is part of every request URL (https://api.telegram.org/bot<token>/<method>).
httpx logs each request's URL at INFO, and our JSON logs record INFO (ops/logs.py), so every
call here quiets the httpx logger, and no error message names the URL.
"""

import html
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC
from importlib.metadata import version
from typing import Any, Self

import httpx

from techjobradar.alerts.rules import OpenJob
from techjobradar.connectors.http_client import TIMEOUT
from techjobradar.normalize.fields import get_path, strings

API_URL = "https://api.telegram.org"
MAX_MESSAGE_LENGTH = 4096  # Bot API: "1-4096 characters after entities parsing"
SECONDS_BETWEEN_MESSAGES = 1.0  # bot FAQ: at most one message per second to the same chat
HEADER_ROOM = 100  # kept free in every message for its header, which is under 70 characters

# Caps that keep one posting's block under about 3,300 units even in the worst case (a field
# of nothing but "&", which escapes to "&amp;"), so a block always fits in a message alone.
MAX_FIELD_LENGTH = 150  # characters of a title, company or location; longer ones end in "…"
MAX_HREF_LENGTH = 1000  # a longer link is left out, and the title is shown without it

TOKEN_VARIABLE = "TJR_TELEGRAM_BOT_TOKEN"
CHAT_VARIABLE = "TJR_TELEGRAM_CHAT_ID"


class TelegramError(RuntimeError):
    """Telegram refused a request, or couldn't be reached. The message never holds the token.

    A RuntimeError, so the command line shows its message instead of a traceback.
    """


@dataclass(frozen=True)
class TelegramChat:
    """Where alerts go: a bot, known by its token, and the chat it writes to."""

    token: str = field(repr=False)  # a secret: kept out of repr(), and so out of logs
    chat_id: str

    @classmethod
    def from_env(cls) -> Self:
        """Read the bot token and chat id from .env, or raise RuntimeError saying what's missing."""
        chat_id = os.environ.get(CHAT_VARIABLE, "").strip()
        if not chat_id:
            raise RuntimeError(
                f"{CHAT_VARIABLE} is not set. Run `make telegram-chat-id` to find it, add it to"
                " .env (docs/alerts.md), and run commands through make so .env is loaded."
            )
        return cls(token=bot_token(), chat_id=chat_id)


@dataclass(frozen=True)
class Message:
    """One Telegram message: its HTML text, and the postings it announces."""

    text: str
    job_ids: tuple[int, ...]


def bot_token() -> str:
    """Return the bot token from .env, or raise RuntimeError if it is not set."""
    token = os.environ.get(TOKEN_VARIABLE, "").strip()
    if not token:
        raise RuntimeError(
            f"{TOKEN_VARIABLE} is not set. Create a bot with @BotFather, add its token to .env"
            " (docs/alerts.md), and run commands through make so .env is loaded."
        )
    return token


def make_telegram_client() -> httpx.Client:
    """Return an httpx.Client for Telegram with our timeouts.

    Its User-Agent names the project only: the contact email is meant for the job boards.
    """
    return httpx.Client(
        headers={"User-Agent": f"TechJobRadar/{version('techjobradar')}"}, timeout=TIMEOUT
    )


def build_messages(jobs: list[OpenJob]) -> list[Message]:
    """Write the postings, in the order given, into as few messages as fit Telegram's limit.

    Each message starts with a header, such as "TechJobRadar: 32 new postings (1/2)". Each
    posting is a block of two lines: its title, linked to the posting, then company,
    location and the date it was posted.
    """
    groups: list[list[tuple[int, str]]] = []
    used = MAX_MESSAGE_LENGTH  # forces a new group for the first posting
    for job in jobs:
        block = _block(job)
        size = 2 + telegram_length(block)  # a blank line, then the block
        if used + size > MAX_MESSAGE_LENGTH - HEADER_ROOM:
            groups.append([])
            used = 0
        groups[-1].append((job.job_id, block))
        used += size

    messages = []
    for number, group in enumerate(groups, start=1):
        header = _header(len(jobs), number, len(groups))
        text = "\n\n".join([header, *(block for _, block in group)])
        messages.append(Message(text, tuple(job_id for job_id, _ in group)))
    return messages


def telegram_length(text: str) -> int:
    """Return a text's length in UTF-16 code units, where an emoji counts as 2.

    That is never less than its length in characters, so whichever way Telegram counts, a
    message measured this way is never over the limit. Tags count too, although Telegram
    doesn't count them: that only leaves some room unused.
    """
    return len(text.encode("utf-16-le")) // 2


def send_message(client: httpx.Client, chat: TelegramChat, text: str) -> None:
    """Send one HTML message to the chat, or raise TelegramError saying why it failed.

    It is tried once only. sendMessage is not idempotent: retrying after a timeout could
    deliver the message twice. The message stays in the outbox instead, and the next
    delivery tries again.
    """
    payload = {
        "chat_id": chat.chat_id,
        "text": text,
        "parse_mode": "HTML",
        "link_preview_options": {"is_disabled": True},  # one link card per posting is noise
    }
    _call(client, chat.token, "sendMessage", payload)


def bot_username(client: httpx.Client, token: str) -> str:
    """Return the bot's username, such as "radar_bot"; raise TelegramError if the token fails.

    getMe is the Bot API's simple method for testing a bot's token.
    """
    me = _call(client, token, "getMe")
    username = me.get("username") if isinstance(me, dict) else None
    if not isinstance(username, str) or not username:
        raise TelegramError("getMe: Telegram's answer has no username")
    return username


def recent_chats(client: httpx.Client, token: str) -> list[tuple[str, str]]:
    """Return (chat id, name) for each chat that sent the bot a message lately, oldest first.

    Telegram keeps a bot's updates for 24 hours. getUpdates doesn't work while a bot has a
    webhook; this project never sets one.
    """
    updates = _call(client, token, "getUpdates")
    chats: dict[str, str] = {}
    for update in updates if isinstance(updates, list) else []:
        chat = get_path(update, "message", "chat")
        if not isinstance(chat, dict) or not isinstance(chat.get("id"), int):
            continue
        name = " ".join(strings([chat.get("first_name"), chat.get("last_name")]))
        username = chat.get("username")
        chats[str(chat["id"])] = f"{name} (@{username})" if username else name
    return list(chats.items())


def _call(
    client: httpx.Client, token: str, method: str, payload: dict[str, Any] | None = None
) -> Any:
    """Call a Bot API method and return its result, or raise TelegramError.

    Errors name the method and what went wrong, never the URL. `from None` hides httpx's own
    exception from tracebacks, because its request carries the URL.
    """
    url = f"{API_URL}/bot{token}/{method}"
    try:
        with _quiet_httpx_log():
            response = client.post(url, json=payload or {})
    except httpx.HTTPError as error:
        raise TelegramError(f"{method}: couldn't reach Telegram ({type(error).__name__})") from None
    try:
        body = response.json()
    except ValueError:
        raise TelegramError(f"{method}: HTTP {response.status_code}, not JSON") from None
    if not isinstance(body, dict) or body.get("ok") is not True:
        reason = body.get("description") if isinstance(body, dict) else None
        raise TelegramError(f"{method}: HTTP {response.status_code}, {reason or 'no reason given'}")
    return body.get("result")


@contextmanager
def _quiet_httpx_log() -> Iterator[None]:
    """Keep httpx from logging a request: its INFO line shows the URL, token included."""
    logger = logging.getLogger("httpx")
    level = logger.level
    logger.setLevel(logging.WARNING)
    try:
        yield
    finally:
        logger.setLevel(level)


def _header(total: int, number: int, count: int) -> str:
    """Return a message's first line, such as "TechJobRadar: 32 new postings (1/2)"."""
    postings = f"{total} new posting{'' if total == 1 else 's'}"
    part = f" ({number}/{count})" if count > 1 else ""
    return f"<b>TechJobRadar</b>: {postings}{part}"


def _block(job: OpenJob) -> str:
    """Write one posting: its title, linked to the posting, then company · location · date."""
    title = _text(job.title)
    href = html.escape(job.url or "", quote=True)
    if href.startswith(("https://", "http://")) and telegram_length(href) <= MAX_HREF_LENGTH:
        title = f'<a href="{href}">{title}</a>'
    details = [_text(job.company)]
    if job.location:
        details.append(_text(job.location))
    if job.posted_at:
        details.append(f"posted {job.posted_at.astimezone(UTC):%Y-%m-%d}")
    return f"{title}\n{' · '.join(details)}"


def _text(value: str) -> str:
    """Cut a field to MAX_FIELD_LENGTH characters and escape it for Telegram's HTML."""
    if len(value) > MAX_FIELD_LENGTH:
        value = value[: MAX_FIELD_LENGTH - 1] + "…"
    return html.escape(value, quote=False)
