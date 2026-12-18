"""Command-line entry point. Run its commands through make, so .env is loaded.

`make discover`, `make fetch`, `make load`, `make alert`, `make telegram-chat-id` and
`make run` run `python -m techjobradar.cli <command>` with the command of the same name;
`make alert-preview` runs `alert --preview`.
"""

import argparse
import dataclasses
import logging
import os
import sys
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

import httpx
import psycopg

from techjobradar.alerts.notify import deliver, pending_jobs, queue_and_record
from techjobradar.alerts.outbox import LocalOutbox, Outbox, Queued
from techjobradar.alerts.rules import Matcher
from techjobradar.alerts.telegram import (
    SECONDS_BETWEEN_MESSAGES,
    Message,
    TelegramChat,
    TelegramError,
    bot_token,
    bot_username,
    build_messages,
    make_telegram_client,
    recent_chats,
    send_message,
)
from techjobradar.config import (
    ALERTS_FILE,
    AUTO_WATCHLIST_NAME,
    DISCOVERY_FILE,
    SEED_LINKS_FILE,
    SEEDS_FILE,
    WATCHLIST_FILE,
    ConfigError,
    WatchedBoard,
    load_alert_rules,
    load_discovery_rules,
    load_ignored_boards,
    load_watchlist,
)
from techjobradar.connectors import CONNECTORS
from techjobradar.connectors.base import FetchResult
from techjobradar.connectors.http_client import make_client
from techjobradar.connectors.landing import RAW_DIR, land, read_landed
from techjobradar.db.connection import connect
from techjobradar.discovery.approval import judge
from techjobradar.discovery.probe import NOT_TRIED, SeedReport, Throttle, probe_seed
from techjobradar.discovery.progress import (
    PROBED_NAME,
    RECHECK_AFTER_DAYS,
    load_last_complete,
    load_probed,
    save_probed,
)
from techjobradar.discovery.report import auto_watchlist_text, candidates_text, describe
from techjobradar.discovery.sources import (
    Gathered,
    Merge,
    gather_seeds,
    merge_seeds,
    seed_key,
)
from techjobradar.load.loader import LoadResult, load_envelope
from techjobradar.ops.logs import json_logging, log_context
from techjobradar.ops.runs import new_run_id

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DISCOVERY_DIR = DATA_DIR / "discovery"
LOG_DIR = DATA_DIR / "logs"

# Statuses that mean a watched board needs a person to look at it.
NEEDS_A_LOOK = ("failed", "not_found")

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    """Read the command line, run the command, and return its exit code."""
    parser = argparse.ArgumentParser(prog="techjobradar", description="TechJobRadar commands.")
    commands = parser.add_subparsers(dest="command", required=True)

    discover = commands.add_parser(
        "discover", help="find job boards from every seed source (see config/discovery.yaml)"
    )
    discover.add_argument("--seeds", type=Path, default=SEEDS_FILE, help="seed file to read")
    discover.add_argument(
        "--out-dir",
        type=Path,
        default=DISCOVERY_DIR,
        help="folder for the candidates file, the downloaded lists and the probe history",
    )

    fetch = commands.add_parser(
        "fetch", help="fetch every board in config/watchlist.yaml and watchlist.auto.yaml once"
    )
    fetch.add_argument("--watchlist", type=Path, default=WATCHLIST_FILE, help="watchlist to read")
    fetch.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="folder for raw responses")
    fetch.add_argument("--log-dir", type=Path, default=LOG_DIR, help="folder for the JSON log")

    load = commands.add_parser(
        "load", help="load every raw response not loaded yet into PostgreSQL, oldest run first"
    )
    load.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="folder of raw responses")
    load.add_argument("--log-dir", type=Path, default=LOG_DIR, help="folder for the JSON log")

    alert = commands.add_parser(
        "alert", help="send each new posting that matches config/alerts.yaml to Telegram, once"
    )
    alert.add_argument("--alerts", type=Path, default=ALERTS_FILE, help="alert rules to read")
    alert.add_argument(
        "--preview", action="store_true", help="print the messages instead; send and record nothing"
    )
    alert.add_argument("--log-dir", type=Path, default=LOG_DIR, help="folder for the JSON log")

    commands.add_parser(
        "telegram-chat-id", help="show the chat id of everyone who messaged your bot lately"
    )

    run = commands.add_parser(
        "run", help="fetch every watched board, load the results, then send alerts"
    )
    run.add_argument("--watchlist", type=Path, default=WATCHLIST_FILE, help="watchlist to read")
    run.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="folder for raw responses")
    run.add_argument("--log-dir", type=Path, default=LOG_DIR, help="folder for the JSON logs")
    run.add_argument("--alerts", type=Path, default=ALERTS_FILE, help="alert rules to read")

    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            return run_fetch(args.watchlist, args.raw_dir, args.log_dir)
        if args.command == "load":
            return run_load(args.raw_dir, args.log_dir)
        if args.command == "alert":
            return run_alert(args.alerts, args.log_dir, outbox=LocalOutbox(), preview=args.preview)
        if args.command == "telegram-chat-id":
            return run_telegram_chat_id()
        if args.command == "run":
            return run_cycle(
                args.watchlist, args.raw_dir, args.log_dir, args.alerts, outbox=LocalOutbox()
            )
        return run_discover(args.seeds, args.out_dir)
    except (ConfigError, RuntimeError) as error:
        # A missing file or setting: show the message, not a traceback.
        print(f"error: {error}", file=sys.stderr)
        return 2
    except psycopg.OperationalError as error:
        print(f"error: can't reach the database ({error}). Is it running? Try `make db-up`.")
        return 2


def run_discover(
    seeds_path: Path,
    out_dir: Path,
    *,
    seed_links_path: Path = SEED_LINKS_FILE,
    discovery_path: Path = DISCOVERY_FILE,
    watchlist_path: Path = WATCHLIST_FILE,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Gather seeds from every source, probe the new ones, and apply the approval rules.

    Everything discovery keeps goes in out_dir: the candidates file, the downloaded lists
    (lists/) and the probe history (probed.jsonl), so a test that passes a temporary folder
    touches nothing real. The auto-approved boards go to watchlist.auto.yaml next to the
    watchlist. Each probe is saved as soon as it ends, so a stopped run can resume and later
    runs probe only new seeds. Returns 1 if any request failed or a list couldn't be
    downloaded this time, so a scheduler can raise an alarm; the files are written either way,
    and a seed whose probe failed keeps its last complete probe, so no board is dropped for it.
    """
    # A mistake in the rules or the ignore list stops the run here, before any request.
    rules = load_discovery_rules(discovery_path)
    ignored = {(b.source, b.token.casefold()) for b in load_ignored_boards(discovery_path)}
    throttle = throttle or Throttle()
    started = datetime.now(UTC)
    lists_dir = out_dir / "lists"
    probed_path = out_dir / PROBED_NAME
    auto_path = watchlist_path.with_name(AUTO_WATCHLIST_NAME)

    with make_client() as client:
        gathered = gather_seeds(
            client,
            seeds_path=seeds_path,
            seed_links_path=seed_links_path,
            discovery_path=discovery_path,
            lists_dir=lists_dir,
            auto_watchlist_path=auto_path,
            sleep=sleep,
        )
        for problem in gathered.problems:
            print(f"skipped ({problem.where}): {problem.reason}", file=sys.stderr)
        watched = _watched_boards(watchlist_path)
        merge = merge_seeds(gathered.sourced, watched)
        earlier = load_probed(probed_path, now=started)
        last_complete = load_last_complete(probed_path)  # read before this run adds to it
        to_probe = [m for m in merge.to_probe if seed_key(m.seed) not in earlier]
        summary = [
            *gathered.summary,
            _merge_note(gathered, merge),
            f"probed in the last {RECHECK_AFTER_DAYS} days: {len(merge.to_probe) - len(to_probe)};"
            f" to probe now: {len(to_probe)}",
        ]
        print("Seeds:\n" + "\n".join(f"  {line}" for line in summary), flush=True)

        new: dict[str, SeedReport] = {}
        width = len(str(len(to_probe)))
        for number, merged in enumerate(to_probe, start=1):
            key = seed_key(merged.seed)
            new[key] = probe_seed(merged.seed, client, throttle, sleep=sleep)
            save_probed(probed_path, key, new[key], probed_at=datetime.now(UTC))
            print(f"[{number:>{width}}/{len(to_probe)}] {describe(new[key])}", flush=True)

    # Every seed's latest probe, under the name and group this run's merge gives it. A probe in
    # which a request failed changes nothing: the seed keeps its last complete probe, with this
    # run's errors, so its board keeps its verdict and the seed is listed under check_again.
    reports = []
    for merged in merge.to_probe:
        key = seed_key(merged.seed)
        report = new[key] if key in new else earlier[key]
        if report.errors and key in last_complete:
            report = dataclasses.replace(last_complete[key], errors=report.errors)
        reports.append(dataclasses.replace(report, seed=merged.seed))
    candidates = judge(reports, rules, watched, ignored)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"candidates-{started:%Y%m%dT%H%M%SZ}.yaml"
    text = candidates_text(reports, candidates, gathered.problems, started=started, sources=summary)
    path.write_text(text, encoding="utf-8")
    _write_in_one_step(auto_path, auto_watchlist_text(candidates))

    verdicts = Counter(candidate.verdict for candidate in candidates)
    unchecked = sum(1 for report in new.values() if report.errors)
    print(
        f"\nDone. Boards found: {len(candidates)}: {verdicts['auto_approved']} auto-approved,"
        f" {verdicts['needs_review']} to review, {verdicts['no_canada_jobs']} without jobs in"
        f" Canada, {verdicts['already_watched']} already watched, {verdicts['ignored']} ignored."
        f" Seeds not fully checked: {unchecked}."
    )
    if unchecked:
        print("They are probed again next run; until then each keeps its last complete check.")
    if not gathered.lists_ok:
        print("A list couldn't be downloaded this time; see Seeds above.")
    print(f"Wrote {os.path.relpath(auto_path)}. Boards to review: see {os.path.relpath(path)}.")
    return 1 if unchecked or not gathered.lists_ok else 0


def _write_in_one_step(path: Path, text: str) -> None:
    """Replace a file with a rename, so `make fetch` never reads half of it."""
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _watched_boards(path: Path) -> set[tuple[str, str]]:
    """Return (source, token in lower case) for every board in the watchlist, if there is one."""
    if not path.exists():
        return set()
    boards, _ = load_watchlist(path)  # `make fetch` reports the watchlist's own problems
    return {(board.source, board.token.casefold()) for board in boards}


def _merge_note(gathered: Gathered, merge: Merge) -> str:
    """Say what merging did, for the summary."""
    duplicates = len(gathered.sourced) - len(merge.to_probe) - len(merge.watched)
    return (
        f"after merging: {len(merge.to_probe)} to probe; {duplicates} merged as duplicates;"
        f" {len(merge.watched)} already watched"
    )


def run_fetch(
    watchlist_path: Path,
    raw_dir: Path,
    log_dir: Path,
    *,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
    run_id: str | None = None,
) -> int:
    """Fetch every watched board once, save the raw responses, and return 1 if any needs a look.

    The boards are those in the watchlist plus those in watchlist.auto.yaml next to it, if
    there is one. A board needs a look when its fetch failed or the board no longer exists.
    run_id defaults to a new one; the "fetch" Lambda passes its own, to name the run's files.
    """
    boards, problems = load_watchlist(watchlist_path)
    auto_path = watchlist_path.with_name(AUTO_WATCHLIST_NAME)
    if auto_path.exists():
        auto_boards, auto_problems = load_watchlist(auto_path)
        known = {(board.source, board.token.casefold()) for board in boards}
        boards += [b for b in auto_boards if (b.source, b.token.casefold()) not in known]
        problems += [
            dataclasses.replace(p, where=f"{AUTO_WATCHLIST_NAME}, {p.where}") for p in auto_problems
        ]
    for problem in problems:
        print(f"skipped a watchlist entry ({problem.where}): {problem.reason}", file=sys.stderr)
    throttle = throttle or Throttle()
    run_id = run_id or new_run_id()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"fetch-{run_id}.jsonl"

    results: list[tuple[WatchedBoard, FetchResult]] = []
    # make_client comes first: without a contact email it fails before any file is created.
    with (
        make_client() as client,
        log_path.open("w", encoding="utf-8") as log_file,
        json_logging(run_id, log_file),
    ):
        logger.info("fetch started", extra={"boards": len(boards)})
        for number, board in enumerate(boards, start=1):
            with log_context(source=board.source, company=board.name):
                result = _fetch_and_land(board, client, throttle, run_id, raw_dir, sleep)
            results.append((board, result))
            print(f"[{number:>3}/{len(boards)}] {board.name}: {_outcome(result)}", flush=True)
        logger.info("fetch finished", extra=_counts(results))

    print("\n" + _summary_table(results))
    attention = [(board, result) for board, result in results if result.status in NEEDS_A_LOOK]
    for board, result in attention:
        print(f"Needs a look: {board.name} ({board.source}/{board.token}): {_outcome(result)}")
    jobs = sum(result.job_count or 0 for _, result in results)
    print(
        f"\nDone. Boards fetched: {len(results)}. Jobs: {jobs}. Needing a look: {len(attention)}."
    )
    print(f"Raw files: {os.path.relpath(raw_dir)}/  JSON log: {os.path.relpath(log_path)}")
    return 1 if attention else 0


def _fetch_and_land(
    board: WatchedBoard,
    client: httpx.Client,
    throttle: Throttle,
    run_id: str,
    raw_dir: Path,
    sleep: Callable[[float], None],
) -> FetchResult:
    """Fetch one board and save the raw response; return the result without its payload.

    Anything unexpected, such as a bug or a full disk, is logged and becomes a failed
    result, so one board can't stop the run.
    """
    connector = CONNECTORS[board.source]
    try:
        if board.source in throttle.resting:
            # The ATS answered 429 earlier in this run. A failed fetch closes nothing, and
            # the board is fetched again next hour.
            result = _failed(board, NOT_TRIED)
        else:
            throttle.wait(board.source)
            result = connector.fetch(client, board.token, sleep=sleep)
            if result.http_status == 429:
                throttle.rest(board.source)
        raw_file = land(result, run_id, board.name, raw_dir)
    except Exception as error:
        logger.exception("could not fetch or save this board")
        return _failed(board, f"{type(error).__name__}: {error}")
    logger.info(
        "fetched",
        extra={
            "status": result.status,
            "http_status": result.http_status,
            "jobs": result.job_count,
            "error": result.error,
            "raw_file": raw_file,
        },
    )
    return dataclasses.replace(result, payload=None)  # it's saved now; free the memory


def _failed(board: WatchedBoard, error: str) -> FetchResult:
    """Return a failed fetch of board that got no response, saying why."""
    return FetchResult(
        source=board.source,
        token=board.token,
        url=CONNECTORS[board.source].list_url(board.token),
        status="failed",
        http_status=None,
        job_count=None,
        payload=None,
        error=error,
        fetched_at=datetime.now(UTC),
    )


def _outcome(result: FetchResult) -> str:
    """Say in a few words how one board's fetch went."""
    if result.status in ("success", "empty"):
        return f"{result.status}, {result.job_count} jobs"
    return f"{result.status} ({result.error})"


def _counts(results: list[tuple[WatchedBoard, FetchResult]]) -> dict[str, int]:
    """Count the boards per status, and all the jobs found, for the run's last log line."""
    counts = dict.fromkeys(("success", "empty", "not_found", "failed"), 0)
    for _, result in results:
        counts[result.status] += 1
    counts["jobs"] = sum(result.job_count or 0 for _, result in results)
    return counts


def _summary_table(results: list[tuple[WatchedBoard, FetchResult]]) -> str:
    """Return a text table with one row per board: company, source, status, HTTP, jobs."""
    width = max([len("company"), *(len(board.name) for board, _ in results)])
    lines = [f"{'company':<{width}}  {'source':<10}  {'status':<9}  {'http':>4}  {'jobs':>5}"]
    for board, result in results:
        http = "-" if result.http_status is None else result.http_status
        jobs = "-" if result.job_count is None else result.job_count
        lines.append(
            f"{board.name:<{width}}  {board.source:<10}  {result.status:<9}  {http:>4}  {jobs:>5}"
        )
    return "\n".join(lines)


def run_cycle(
    watchlist_path: Path,
    raw_dir: Path,
    log_dir: Path,
    alerts_path: Path,
    *,
    outbox: Outbox,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """One full local cycle: fetch every watched board, load everything landed, send alerts.

    Alerts are skipped, with a note, if there is no alerts file. alerts_path and outbox have
    no default, so a test can't send real alerts by forgetting them. Returns the worst exit
    code, so any step needing a look gives 1.
    """
    fetch_code = run_fetch(watchlist_path, raw_dir, log_dir, throttle=throttle, sleep=sleep)
    print("\nLoading into PostgreSQL ...", flush=True)
    load_code = run_load(raw_dir, log_dir)
    if not alerts_path.exists():
        print(
            f"\nAlerts skipped: {os.path.relpath(alerts_path)} not found."
            " Create it from alerts.example.yaml to get alerts."
        )
        return max(fetch_code, load_code)
    print("\nSending alerts ...", flush=True)
    alert_code = run_alert(alerts_path, log_dir, outbox=outbox, sleep=sleep)
    return max(fetch_code, load_code, alert_code)


def run_alert(
    alerts_path: Path,
    log_dir: Path,
    *,
    outbox: Outbox,
    preview: bool = False,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Queue each open posting that matches the alert rules and wasn't sent before, then deliver.

    Two halves (alerts/notify.py):
    1. Queue: the new postings go into Telegram messages of up to 4096 characters, newest
       posted first. One transaction records them in ops.alerts_sent and puts the messages
       in the outbox.
    2. Deliver: every message pending in the outbox is sent, oldest first, including ones
       left by an earlier run, even when this run found nothing new.

    outbox has no default, so a test can't queue into data/outbox/ by forgetting it.
    With preview, the new messages are printed instead: nothing is queued, sent or recorded,
    and no Telegram settings are needed. Returns 1 if a message couldn't be queued or sent;
    it stays pending, and the next run tries again.
    """
    matcher = Matcher.from_rules(load_alert_rules(alerts_path))  # a mistake stops the run here
    chat = None if preview else TelegramChat.from_env()  # and so does a missing setting
    with connect(autocommit=True) as conn:
        if chat is None:
            messages = _new_messages(conn, matcher)
            if not messages:
                print("Alerts: no new matching postings.")
                return 0
            postings = sum(len(message.job_ids) for message in messages)
            print("\n\n".join(message.text for message in messages))
            print(
                f"\nPreview: {postings} postings in {len(messages)} messages."
                " Nothing was sent or recorded."
            )
            return 0

        run_id = new_run_id()
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / f"alert-{run_id}.jsonl"
        with log_path.open("w", encoding="utf-8") as log_file, json_logging(run_id, log_file):
            code = queue_new_alerts(conn, matcher, outbox, run_id=run_id)
            if code == 0:
                code = deliver_alerts(outbox, chat, sleep)
        print(f"JSON log: {os.path.relpath(log_path)}")
        return code


def _new_messages(conn: psycopg.Connection, matcher: Matcher) -> list[Message]:
    """Return the messages announcing every new matching posting, newest posted first."""
    pending = pending_jobs(conn)
    unplaced = sum(1 for job in pending if job.in_canada is None)
    if unplaced:
        print(
            f"Note: alerts skip {unplaced} open posting(s) loaded before the location"
            " columns existed, until a load sees them again."
        )
    return build_messages([job for job in pending if matcher.matches(job)])


def queue_new_alerts(
    conn: psycopg.Connection, matcher: Matcher, outbox: Outbox, *, run_id: str
) -> int:
    """Queue the new matching postings: record them and put their messages in the outbox.

    The first half of an alert (alerts/notify.py). Needs the database, not Telegram, so the
    "load" Lambda runs it inside the VPC. Returns 1 if they couldn't be queued; nothing is
    recorded then, and the next run tries again.
    """
    messages = _new_messages(conn, matcher)
    if not messages:
        print("Alerts: no new matching postings.")
        return 0
    postings = sum(len(message.job_ids) for message in messages)
    try:
        queue_and_record(conn, outbox, messages, run_id=run_id, queued_at=datetime.now(UTC))
    except (psycopg.Error, OSError) as error:
        logger.error("alerts not queued", extra={"error": str(error)})
        print(
            f"Needs a look: the new postings weren't queued ({error})."
            " Nothing was recorded; the next run tries again."
        )
        return 1
    logger.info("alerts queued", extra={"messages": len(messages), "postings": postings})
    print(f"Alerts: queued {postings} new postings in {len(messages)} messages.")
    return 0


def deliver_alerts(outbox: Outbox, chat: TelegramChat, sleep: Callable[[float], None]) -> int:
    """Send every message pending in the outbox, oldest first; stop at the first failure.

    The second half of an alert (alerts/notify.py). Needs Telegram, not the database, so the
    "notify" Lambda runs it outside the VPC. Messages sent are marked sent. Returns 1 if one
    wasn't; it stays pending with those after it.
    """
    total = len(outbox.pending())
    if not total:
        return 0
    number = 0

    def send(item: Queued) -> None:
        nonlocal number
        number += 1
        if number > 1:
            sleep(SECONDS_BETWEEN_MESSAGES)  # Telegram's limit for one chat
        send_message(client, chat, item.message.text)
        postings = len(item.message.job_ids)
        logger.info("alert sent", extra={"part": number, "item": item.name, "postings": postings})
        print(f"  sent message {number}/{total}: {postings} postings")

    with make_telegram_client() as client:
        try:
            deliver(outbox, send)
        except (TelegramError, OSError) as error:
            logger.error("alert not sent", extra={"part": number, "error": str(error)})
            print(
                f"Needs a look: message {number}/{total} wasn't sent ({error})."
                " It stays in the outbox with any after it; the next run sends them."
            )
            return 1
    print(f"Alerts: sent {total} messages.")
    return 0


def run_telegram_chat_id() -> int:
    """Print the bot's link, and the chat id of everyone who messaged the bot lately.

    Needs only the bot token, and checks it first: Telegram refuses getMe for a wrong token.
    Returns 1 if nobody has messaged the bot in the last 24 hours.
    """
    token = bot_token()
    with make_telegram_client() as client:
        try:
            username = bot_username(client, token)
        except TelegramError as error:
            raise TelegramError(
                f"{error}. If Telegram says Unauthorized or Not Found, check"
                " TJR_TELEGRAM_BOT_TOKEN in .env: the whole token from @BotFather, with no"
                " quotes or spaces."
            ) from None
        chats = recent_chats(client, token)
    link = f"https://t.me/{username}"
    print(f"Your bot: @{username} ({link})")
    if not chats:
        print(
            f"No messages yet. Open {link}, press Start (or send any message), then run this"
            " again within 24 hours."
        )
        return 1
    for chat_id, name in chats:
        print(f"chat id {chat_id}: {name}")
    print("Add yours to .env as TJR_TELEGRAM_CHAT_ID=<chat id>.")
    return 0


@dataclasses.dataclass(frozen=True)
class LandedFile:
    """A raw file in raw_dir, saved by fetch as <source>/<token>/<run_id>.json.gz."""

    path: Path
    source: str
    token: str
    run_id: str


def run_load(raw_dir: Path, log_dir: Path) -> int:
    """Load every landed file not loaded yet into PostgreSQL, oldest run first.

    Loading in run order means a board's newer run always comes after its older ones. Each
    file is its own transaction (techjobradar/load/loader.py): a file that can't be loaded is
    logged, stays unloaded, and is tried again next time. Returns 1 if a board looks
    suspiciously empty or a file couldn't be loaded, so a scheduler can raise an alarm.
    """
    results: list[LoadResult] = []
    errors: list[tuple[LandedFile, str]] = []
    with connect(autocommit=True) as conn:
        pending = _pending_files(raw_dir, _last_loaded_runs(conn))
        if not pending:
            print("Nothing to load: every raw file is loaded already.")
            return 0
        log_dir.mkdir(parents=True, exist_ok=True)
        for run_id, run_files in groupby(pending, key=lambda file: file.run_id):
            files = list(run_files)
            print(f"Run {run_id}: {len(files)} files", flush=True)
            log_path = log_dir / f"load-{run_id}.jsonl"
            with log_path.open("a", encoding="utf-8") as log_file, json_logging(run_id, log_file):
                for file in files:
                    try:
                        result = _load_file(conn, file)
                    except Exception as error:  # logged in _load_file; go on with the rest
                        errors.append((file, f"{type(error).__name__}: {error}"))
                        continue
                    results.append(result)
                    if note := _load_note(result):
                        print(f"  {result.company} ({result.source}): {note}", flush=True)
        open_now = conn.execute("SELECT count(*) FROM core.jobs WHERE status = 'open'").fetchone()

    suspicious = [result for result in results if result.outcome == "suspicious_empty"]
    print()
    for result in suspicious:
        print(f"Needs a look: {result.company} ({result.source}): {_load_note(result)}")
    for file, error in errors:
        print(f"Needs a look: {os.path.relpath(file.path)}: could not load ({error})")
    loaded = [result for result in results if result.outcome != "skipped"]
    print(
        f"Done. Files loaded: {len(loaded)}."
        f" New: {sum(r.new for r in loaded)}. Reopened: {sum(r.reopened for r in loaded)}."
        f" Closed: {sum(r.closed for r in loaded)}."
        f" Open postings now: {open_now[0] if open_now else 0}."
        f" Needing a look: {len(suspicious) + len(errors)}."
    )
    print(f"JSON logs: {os.path.relpath(log_dir)}/load-<run_id>.jsonl")
    return 1 if suspicious or errors else 0


def _last_loaded_runs(conn: psycopg.Connection) -> dict[tuple[str, str], str]:
    """Return {(source, token in lower case): last loaded run_id} for every loaded board."""
    rows = conn.execute(
        "SELECT source, lower(board_token), last_run_id FROM core.companies"
        " WHERE last_run_id IS NOT NULL"
    ).fetchall()
    return {(source, token): run_id for source, token, run_id in rows}


def _pending_files(raw_dir: Path, last_runs: dict[tuple[str, str], str]) -> list[LandedFile]:
    """Return the landed files newer than their board's last loaded run, oldest run first.

    This only saves reading files that are loaded already: load_envelope checks again.
    """
    files = []
    for path in raw_dir.glob("*/*/*.json.gz"):
        file = LandedFile(
            path,
            source=path.parent.parent.name,
            token=path.parent.name,
            run_id=path.name.removesuffix(".json.gz"),
        )
        if file.run_id > last_runs.get((file.source, file.token.lower()), ""):
            files.append(file)
    return sorted(files, key=lambda file: (file.run_id, file.source, file.token.lower()))


def _load_file(conn: psycopg.Connection, file: LandedFile) -> LoadResult:
    """Read one landed file and load it; log any error under the file's board, then re-raise."""
    company = file.token  # until the file is read and gives the company's name
    try:
        envelope = read_landed(file.path)
        company = envelope["company"]
        with log_context(source=file.source, company=company):
            return load_envelope(conn, envelope)
    except Exception:
        with log_context(source=file.source, company=company):
            logger.exception("could not load this raw file", extra={"file": file.path})
        raise


def _load_note(result: LoadResult) -> str | None:
    """Say in a few words what loading one board did; None if it changed nothing."""
    if result.outcome == "suspicious_empty":
        return f"suspicious empty: no postings came back, so all {result.open} stay open"
    if result.outcome == "fetch_failed":
        return "fetch failed, so no posting changed"
    counts = [
        (result.new, "new"),
        (result.reopened, "reopened"),
        (result.closed, "closed"),
        (result.missed - result.closed, "missing (not closed yet)"),
        (result.skipped_jobs, "jobs left out (see the JSON log)"),
    ]
    return ", ".join(f"{count} {label}" for count, label in counts if count) or None


if __name__ == "__main__":
    sys.exit(main())
