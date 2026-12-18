"""Prove the Lambda handlers run the pipeline through S3: fetch uploads a run, load loads it
and queues alerts, notify delivers them; and that the S3 outbox keeps the outbox's promises.

A small in-memory fake stands in for S3 (FakeS3), with only the calls the handlers make, and
the S3 errors they handle. It can't prove S3 itself behaves as documented; the first runs on
AWS check that (Step 6.5). respx plays the job board and Telegram.
"""

import io
import json
import tarfile
from pathlib import Path
from typing import Any

import psycopg
import pytest
import respx
from botocore.exceptions import ClientError

from techjobradar.alerts.telegram import Message, TelegramChat
from techjobradar.aws import handlers
from techjobradar.aws.s3_outbox import S3Outbox
from techjobradar.connectors import CONNECTORS
from techjobradar.discovery.probe import Throttle

BUCKET = "techjobradar-test"
TOKEN = "123456:SECRET-token"
OK = {"ok": True, "result": {"message_id": 1}}
RULES = """\
roles: [software engineer]
levels: [intern]
exclude: []
places: {canada: false, ontario: true, remote_canada: true, remote_anywhere: false}
"""


def _error(code: str, status: int) -> ClientError:
    """Return the error boto3 raises when S3 answers with this code and HTTP status."""
    return ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}}, ""
    )


class FakeS3:
    """An in-memory S3 bucket that answers the calls the handlers and the S3 outbox make."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.broken = False  # True: every call fails, like S3 unreachable

    def _check(self, bucket: str) -> None:
        if self.broken:
            raise _error("ServiceUnavailable", 503)
        assert bucket == BUCKET

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **options: str) -> None:
        self._check(Bucket)
        if options.get("IfNoneMatch") == "*" and Key in self.objects:
            raise _error("PreconditionFailed", 412)
        self.objects[Key] = Body

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self._check(Bucket)
        if Key not in self.objects:
            raise _error("NoSuchKey", 404)
        return {"Body": io.BytesIO(self.objects[Key])}

    def head_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self._check(Bucket)
        if Key not in self.objects:
            raise _error("404", 404)
        return {}

    def upload_file(self, *, Filename: str, Bucket: str, Key: str) -> None:
        self._check(Bucket)
        self.objects[Key] = Path(Filename).read_bytes()

    def download_file(self, *, Bucket: str, Key: str, Filename: str) -> None:
        self._check(Bucket)
        if Key not in self.objects:
            raise _error("404", 404)
        Path(Filename).write_bytes(self.objects[Key])

    def copy_object(self, *, Bucket: str, Key: str, CopySource: dict[str, str]) -> None:
        self._check(Bucket)
        self.objects[Key] = self.objects[CopySource["Key"]]

    def delete_object(self, *, Bucket: str, Key: str) -> None:
        self._check(Bucket)
        self.objects.pop(Key, None)

    def get_paginator(self, operation: str) -> "FakeS3":
        assert operation == "list_objects_v2"
        return self

    def paginate(self, *, Bucket: str, Prefix: str) -> list[dict[str, Any]]:
        self._check(Bucket)
        keys = sorted(key for key in self.objects if key.startswith(Prefix))
        return [{"Contents": [{"Key": key} for key in keys]}] if keys else [{}]

    def keys(self, prefix: str) -> list[str]:
        """Return the keys under prefix, sorted. Test helper; not an S3 call."""
        return sorted(key for key in self.objects if key.startswith(prefix))


@pytest.fixture
def s3() -> FakeS3:
    """A bucket holding a watchlist with one Greenhouse board, and the alert rules."""
    bucket = FakeS3()
    bucket.objects["config/watchlist.yaml"] = (
        b"companies:\n  - {name: Acme, source: greenhouse, token: acme}\n"
    )
    bucket.objects["config/alerts.yaml"] = RULES.encode()
    return bucket


@pytest.fixture
def board(respx_mock: respx.MockRouter, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fake Acme board with one intern posting in Toronto and one senior role."""
    monkeypatch.setenv("TJR_CONTACT_EMAIL", "test@example.org")
    jobs = [
        {
            "id": number,
            "title": title,
            "location": {"name": "Toronto, ON"},
            "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{number}",
        }
        for number, title in ((1, "Software Engineer Intern"), (2, "Senior Software Engineer"))
    ]
    url = CONNECTORS["greenhouse"].list_url("acme")
    respx_mock.get(url).respond(json={"jobs": jobs, "meta": {"total": 2}})


def fetch(s3: FakeS3) -> str:
    """Run the fetch handler without waiting; return the run id."""
    result = handlers.fetch_run(s3, BUCKET, throttle=Throttle(interval=0), sleep=lambda s: None)
    return result["run_id"]


def open_jobs(db: psycopg.Connection) -> list[tuple[Any, ...]]:
    return db.execute(
        "SELECT source_job_id, title, status FROM core.jobs ORDER BY source_job_id"
    ).fetchall()


# The handlers.


def test_fetch_uploads_the_run_as_one_tar_then_the_marker(s3: FakeS3, board: None) -> None:
    run_id = fetch(s3)

    assert s3.keys("raw/") == [f"raw/{run_id}.tar"]
    with tarfile.open(fileobj=io.BytesIO(s3.objects[f"raw/{run_id}.tar"])) as tar:
        assert f"./greenhouse/acme/{run_id}.json.gz" in tar.getnames()
    marker = json.loads(s3.objects[f"runs/{run_id}.json"])
    assert marker == {"run_id": run_id, "raw_key": f"raw/{run_id}.tar", "fetch_exit_code": 0}


def test_load_loads_the_run_and_queues_its_alerts(
    db: psycopg.Connection, s3: FakeS3, board: None
) -> None:
    run_id = fetch(s3)
    event = {"Records": [{"s3": {"object": {"key": f"runs/{run_id}.json"}}}]}

    result = handlers.load_run(s3, BUCKET, handlers.run_id_from_event(event))

    assert result["exit_code"] == 0
    assert [status for _, _, status in open_jobs(db)] == ["open", "open"]
    [item] = s3.keys("outbox/")  # the intern posting only
    assert item.startswith(f"outbox/{run_id}-001-")


def test_loading_a_run_twice_changes_nothing(
    db: psycopg.Connection, s3: FakeS3, board: None
) -> None:
    run_id = fetch(s3)
    handlers.load_run(s3, BUCKET, run_id)
    jobs, outbox = open_jobs(db), s3.keys("outbox/")

    assert handlers.load_run(s3, BUCKET, run_id)["exit_code"] == 0  # a repeated S3 event

    assert open_jobs(db) == jobs
    assert s3.keys("outbox/") == outbox


def test_load_skips_alerts_without_rules(
    db: psycopg.Connection,
    s3: FakeS3,
    board: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del s3.objects["config/alerts.yaml"]
    run_id = fetch(s3)

    handlers.load_run(s3, BUCKET, run_id)

    assert s3.keys("outbox/") == []
    assert "Alerts skipped: config/alerts.yaml is not in the bucket." in capsys.readouterr().out


def test_notify_delivers_the_outbox_and_moves_what_it_sent(
    s3: FakeS3, respx_mock: respx.MockRouter, capsys: pytest.CaptureFixture[str]
) -> None:
    telegram = respx_mock.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage").respond(json=OK)
    S3Outbox(s3, BUCKET).put("20261202T150000Z-001-1", Message("hello", (1,)))

    result = handlers.notify_run(s3, BUCKET, TelegramChat(TOKEN, "42"), sleep=lambda s: None)

    assert result["exit_code"] == 0
    assert telegram.call_count == 1
    assert s3.keys("outbox/") == []
    assert s3.keys("outbox-sent/") == ["outbox-sent/20261202T150000Z-001-1.json"]
    finished = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert finished["message"] == "lambda finished"
    assert "SECRET" not in json.dumps(finished)


def test_a_load_can_be_asked_for_by_run_id() -> None:
    assert handlers.run_id_from_event({"run_id": "20261202T150000Z"}) == "20261202T150000Z"


def test_an_event_on_another_prefix_is_refused() -> None:
    event = {"Records": [{"s3": {"object": {"key": "raw/20261202T150000Z.tar"}}}]}
    with pytest.raises(ValueError, match="not a run marker"):
        handlers.run_id_from_event(event)


# The S3 outbox keeps the local outbox's promises.

FIRST = Message("first", (1,))
SECOND = Message("second", (2,))


def test_s3_messages_wait_in_order_until_marked_sent(s3: FakeS3) -> None:
    outbox = S3Outbox(s3, BUCKET)
    outbox.put("run-002", SECOND)
    outbox.put("run-001", FIRST)

    assert [(item.name, item.message) for item in outbox.pending()] == [
        ("run-001", FIRST),
        ("run-002", SECOND),
    ]
    outbox.mark_sent("run-001")
    assert [item.name for item in outbox.pending()] == ["run-002"]


def test_an_s3_name_is_used_once_even_after_sending(s3: FakeS3) -> None:
    outbox = S3Outbox(s3, BUCKET)
    outbox.put("run-001", FIRST)

    with pytest.raises(FileExistsError):
        outbox.put("run-001", SECOND)  # still pending: the conditional PUT refuses it
    outbox.mark_sent("run-001")
    with pytest.raises(FileExistsError):
        outbox.put("run-001", SECOND)  # already sent


def test_s3_errors_become_os_errors(s3: FakeS3) -> None:
    s3.broken = True
    outbox = S3Outbox(s3, BUCKET)

    for call in (lambda: outbox.put("run-001", FIRST), outbox.pending):
        with pytest.raises(OSError, match="S3 outbox: could not"):
            call()


def test_an_s3_outage_while_queuing_records_nothing(
    db: psycopg.Connection, s3: FakeS3, board: None
) -> None:
    run_id = fetch(s3)
    real_put = s3.put_object

    def outbox_down(**arguments: Any) -> None:
        if arguments["Key"].startswith("outbox/"):
            raise _error("ServiceUnavailable", 503)
        real_put(**arguments)

    s3.put_object = outbox_down  # type: ignore[method-assign]

    assert handlers.load_run(s3, BUCKET, run_id)["exit_code"] == 1

    # Rolled back: the postings stay pending, and the next run queues them.
    assert db.execute("SELECT count(*) FROM ops.alerts_sent").fetchone() == (0,)


# api: the dashboard behind a Function URL, and the hand-written check on RDS.


def function_url_event(path: str, query: str = "") -> dict[str, Any]:
    """A GET as a Lambda Function URL delivers it (payload format 2.0), trimmed to what's read."""
    return {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": query,
        "headers": {"host": "abc.lambda-url.ca-central-1.on.aws", "accept": "application/json"},
        "requestContext": {
            "http": {
                "method": "GET",
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.7",
                "userAgent": "test",
            },
            "domainName": "abc.lambda-url.ca-central-1.on.aws",
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }


def test_api_answers_a_function_url_request(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TJR_PUBLIC", "1")

    response = handlers.api(function_url_event("/api/config"), None)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"public": True}


def test_api_passes_the_query_string_on(db: psycopg.Connection) -> None:
    company_id = db.execute(
        "INSERT INTO core.companies (source, board_token, name)"
        " VALUES ('greenhouse', 'acme', 'Acme') RETURNING company_id"
    ).fetchone()[0]
    for number, in_canada in ((1, True), (2, False)):
        db.execute(
            "INSERT INTO core.jobs (company_id, source_job_id, title, status, first_seen_at,"
            " last_seen_at, in_canada, in_ontario, remote)"
            " VALUES (%s, %s, 'Data Engineer', 'open', now(), now(), %s, false, false)",
            (company_id, str(number), in_canada),
        )

    everything = handlers.api(function_url_event("/api/jobs"), None)
    canada = handlers.api(function_url_event("/api/jobs", "canada=true"), None)

    assert json.loads(everything["body"])["total"] == 2
    assert json.loads(canada["body"])["total"] == 1


def test_api_runs_the_hand_written_check_when_asked(
    db: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    result = handlers.api({"check_counts": True}, None)

    assert {"summary", "regions", "intern_summary", "intern_skills_gta"} <= set(result["checks"])
    assert result["checks"]["summary"] == [[0, 0, 0, 0]]
    printed = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert printed[-1]["message"] == "lambda finished"  # the line the alarms count
    assert [line["check"] for line in printed[:-1]] == list(result["checks"])


def test_the_check_runs_with_real_numbers_in_it(
    db: psycopg.Connection, capsys: pytest.CaptureFixture[str]
) -> None:
    # On an empty database every median is NULL; with paid internships it is a PostgreSQL
    # numeric (Decimal). The first run on RDS crashed there: json.dumps refused the Decimal.
    company_id = db.execute(
        "INSERT INTO core.companies (source, board_token, name)"
        " VALUES ('greenhouse', 'acme', 'Acme') RETURNING company_id"
    ).fetchone()[0]
    for number in range(1, 4):
        db.execute(
            "INSERT INTO core.jobs (company_id, source_job_id, title, status, first_seen_at,"
            " last_seen_at, in_canada, in_ontario, remote, pay_low, pay_high, pay_currency,"
            " pay_period) VALUES (%s, %s, 'Data Intern', 'open', now(), now(), true, true, false,"
            " 25.50, 30.25, 'CAD', 'hour')",
            (company_id, str(number)),
        )

    result = handlers.api({"check_counts": True}, None)

    assert result["checks"]["intern_pay_ontario"] == [[3, 27.88]]  # floats, not Decimals
    json.dumps(result)  # what Lambda does with the return value
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["exit_code"] == 0
