"""The five Lambda entry points, all in one container image (PLAN.md §2, docs/aws-setup.md).

Each handler only moves files between S3 and /tmp and calls the same functions `make` runs,
so the pipeline behaves the same on a laptop and on AWS:

    fetch   (hourly, outside the VPC): config/ -> run_fetch -> raw/<run_id>.tar, runs/<run_id>.json
    load    (on runs/, in the VPC):    raw/<run_id>.tar -> run_load -> RDS; queue alerts -> outbox/
    notify  (hourly at :15, outside the VPC): outbox/ -> Telegram -> outbox-sent/
    migrate (by hand, in the VPC):     sql/migrations -> RDS
    api     (Function URL behind CloudFront, in the VPC): the dashboard's FastAPI app -> RDS

- Every invocation works in a fresh temporary folder: Lambda can reuse /tmp between
  invocations, and a leftover file must never be loaded twice or uploaded with another run.
- The commands write JSON logs to files. Each handler prints them to stdout when it ends,
  where CloudWatch Logs picks them up, then prints one "lambda finished" line with the exit
  code, for the alarms (Step 6.7).
- A command that needs a look (exit code 1) doesn't fail the invocation: Lambda would retry
  it, and a retry can't fix a board that is down. Anything unexpected raises, and fails it.

Settings come from environment variables set on each function:
- TJR_BUCKET: the bucket, for every handler but migrate;
- TJR_CONTACT_EMAIL: fetch, for the User-Agent;
- DATABASE_URL: load, migrate and api;
- TJR_PUBLIC=1: api, the public site (techjobradar/api/app.py);
- TJR_TELEGRAM_CHAT_ID and TJR_TELEGRAM_TOKEN_PARAMETER (the SSM parameter holding the bot
  token): notify.
"""

import json
import os
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

from techjobradar.alerts.rules import Matcher
from techjobradar.alerts.telegram import TelegramChat
from techjobradar.api.checks import run_checks
from techjobradar.aws.s3_outbox import S3Outbox
from techjobradar.cli import deliver_alerts, queue_new_alerts, run_fetch, run_load
from techjobradar.config import AUTO_WATCHLIST_NAME, load_alert_rules
from techjobradar.db.connection import connect
from techjobradar.db.migrate import run_migrations
from techjobradar.discovery.probe import Throttle
from techjobradar.ops.logs import json_logging
from techjobradar.ops.runs import new_run_id

CONFIG_PREFIX = "config/"
WATCHLIST_NAME = "watchlist.yaml"
ALERTS_NAME = "alerts.yaml"

_token_cache: dict[str, str] = {}  # the bot token, kept while Lambda reuses this process
_api_adapter: list[Any] = []  # the dashboard app wrapped for Lambda, built on first use


# Lambda calls these, as module.function: techjobradar.aws.handlers.fetch and so on.


def fetch(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Fetch every watched board once and upload the run to S3."""
    return fetch_run(_s3(), _bucket())


def load(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Load the run named by an S3 event on runs/, or by {"run_id": ...}, then queue alerts."""
    return load_run(_s3(), _bucket(), run_id_from_event(event))


def notify(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Send every message pending in the outbox. The event doesn't matter."""
    chat = TelegramChat(token=_bot_token(), chat_id=os.environ["TJR_TELEGRAM_CHAT_ID"])
    return notify_run(_s3(), _bucket(), chat)


def migrate(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Apply the pending migrations to the database in DATABASE_URL."""
    applied = run_migrations()
    print(f"Applied {len(applied)} migrations: {', '.join(applied) or 'none'}")
    return _finished("migrate", new_run_id(), 0, applied=applied)


def api(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """Answer one dashboard request, or run the hand-written check of the Market numbers.

    - A Function URL event (an HTTP request forwarded by CloudFront) goes to the FastAPI app,
      through Mangum, which turns the event into the request FastAPI expects and its response
      back into what Lambda returns.
    - {"check_counts": true}, sent by hand with `aws lambda invoke`, runs sql/check_counts.sql
      on RDS and prints the rows, to compare with the live page (PLAN.md Step 8's "done when").
      RDS can't be reached from the laptop, so this is how the check runs there.
    """
    if event.get("check_counts"):
        return check_counts_run()
    if not _api_adapter:
        # Imported here, not at the top, so fetch, load and notify don't load FastAPI.
        from mangum import Mangum

        from techjobradar.api.app import app as dashboard

        _api_adapter.append(Mangum(dashboard, lifespan="off"))
    return _api_adapter[0](event, context)


# The work itself, with S3 passed in so tests can use a fake.


def fetch_run(
    s3: Any,
    bucket: str,
    *,
    throttle: Throttle | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Run `make fetch` in /tmp, then upload raw/<run_id>.tar and, last, runs/<run_id>.json.

    The whole run goes up as one tar file: one PUT instead of one per board (PLAN.md §10).
    runs/<run_id>.json is written after the tar, so the load it triggers always finds it.
    """
    run_id = new_run_id()
    with TemporaryDirectory() as folder:
        work = Path(folder)
        config = work / "config"
        for name in (WATCHLIST_NAME, AUTO_WATCHLIST_NAME):
            _download_config(s3, bucket, name, config)
        raw_dir = work / "raw"
        try:
            code = run_fetch(
                config / WATCHLIST_NAME,
                raw_dir,
                work / "logs",
                throttle=throttle,
                sleep=sleep,
                run_id=run_id,
            )
        finally:
            _print_logs(work / "logs")
        raw_dir.mkdir(parents=True, exist_ok=True)  # an empty watchlist lands nothing
        tar_path = work / f"{run_id}.tar"
        with tarfile.open(tar_path, "w") as tar:  # the files are gzipped already
            tar.add(raw_dir, arcname=".")
        s3.upload_file(Filename=str(tar_path), Bucket=bucket, Key=f"raw/{run_id}.tar")
        marker = {"run_id": run_id, "raw_key": f"raw/{run_id}.tar", "fetch_exit_code": code}
        s3.put_object(Bucket=bucket, Key=f"runs/{run_id}.json", Body=json.dumps(marker).encode())
    return _finished("fetch", run_id, code)


def load_run(s3: Any, bucket: str, run_id: str) -> dict[str, Any]:
    """Run `make load` on one run's files, then queue the new matching postings to outbox/.

    Loading the same run twice changes nothing (CLAUDE.md rule 2): the loader skips a run
    already loaded, and queuing finds no new postings. So a repeated S3 event is harmless.
    Alerts are skipped, with a note, if config/alerts.yaml isn't in the bucket.
    """
    with TemporaryDirectory() as folder:
        work = Path(folder)
        tar_path = work / f"{run_id}.tar"
        s3.download_file(Bucket=bucket, Key=f"raw/{run_id}.tar", Filename=str(tar_path))
        raw_dir = work / "raw"
        with tarfile.open(tar_path) as tar:
            tar.extractall(raw_dir, filter="data")  # refuses paths that leave raw_dir
        try:
            code = run_load(raw_dir, work / "logs")
        finally:
            _print_logs(work / "logs")

        alerts_path = _download_config(s3, bucket, ALERTS_NAME, work / "config")
        if alerts_path is None:
            print(f"Alerts skipped: {CONFIG_PREFIX}{ALERTS_NAME} is not in the bucket.")
            return _finished("load", run_id, code)
        matcher = Matcher.from_rules(load_alert_rules(alerts_path))
        with connect(autocommit=True) as conn, json_logging(run_id, sys.stdout):
            alert_code = queue_new_alerts(conn, matcher, S3Outbox(s3, bucket), run_id=run_id)
    return _finished("load", run_id, max(code, alert_code))


def notify_run(
    s3: Any,
    bucket: str,
    chat: TelegramChat,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Send every message pending in outbox/, oldest first, as `make alert` does."""
    run_id = new_run_id()
    with json_logging(run_id, sys.stdout):
        code = deliver_alerts(S3Outbox(s3, bucket), chat, sleep)
    return _finished("notify", run_id, code)


def check_counts_run() -> dict[str, Any]:
    """Run every query of sql/check_counts.sql on a read-only connection; print and return it."""
    with connect(autocommit=True, read_only=True) as conn:
        checks = run_checks(conn)
    for name, rows in checks.items():
        print(json.dumps({"check": name, "rows": rows}, default=str))
    return _finished("api", new_run_id(), 0, checks=checks)


def run_id_from_event(event: dict[str, Any]) -> str:
    """Return the run id from an S3 event on runs/<run_id>.json, or from {"run_id": ...}.

    The second form is for loading a run again by hand (docs/runbook.md).
    """
    if "run_id" in event:
        return str(event["run_id"])
    [record] = event["Records"]  # S3 sends one record per event notification
    key = unquote_plus(record["s3"]["object"]["key"])  # keys in S3 events are URL-encoded
    if not (key.startswith("runs/") and key.endswith(".json")):
        raise ValueError(f"not a run marker: {key}")
    return key.removeprefix("runs/").removesuffix(".json")


# Helpers.


def _s3() -> Any:
    """Return an S3 client for the function's own region."""
    return boto3.client("s3")


def _bucket() -> str:
    """Return the bucket in TJR_BUCKET."""
    return os.environ["TJR_BUCKET"]


def _bot_token() -> str:
    """Return the bot token from SSM Parameter Store, decrypted; cached for warm invocations."""
    name = os.environ["TJR_TELEGRAM_TOKEN_PARAMETER"]
    if name not in _token_cache:
        answer = boto3.client("ssm").get_parameter(Name=name, WithDecryption=True)
        _token_cache[name] = answer["Parameter"]["Value"]
    return _token_cache[name]


def _download_config(s3: Any, bucket: str, name: str, folder: Path) -> Path | None:
    """Download config/<name> into folder; return its path, or None if it isn't there."""
    try:
        body = s3.get_object(Bucket=bucket, Key=f"{CONFIG_PREFIX}{name}")["Body"].read()
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") == "NoSuchKey":
            return None
        raise
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(body)
    return path


def _print_logs(log_dir: Path) -> None:
    """Print every JSON log line the command wrote, for CloudWatch Logs."""
    for path in sorted(log_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            print(line)


def _finished(handler: str, run_id: str, code: int, **fields: Any) -> dict[str, Any]:
    """Print and return the invocation's last line: the JSON the alarms count."""
    line = {"message": "lambda finished", "handler": handler, "run_id": run_id, "exit_code": code}
    line.update(fields)
    print(json.dumps(line))
    return line
