"""Prove the two halves of an alert: queuing records postings and fills the outbox together,
or not at all; delivery sends what is pending in order and keeps what failed for next time.

Queuing tests load postings into the test database through the real loader (the db fixture).
Delivery tests need no database: they use a local outbox in a temporary folder.
"""

from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest

from techjobradar.alerts.notify import deliver, pending_jobs, queue_and_record
from techjobradar.alerts.outbox import LocalOutbox, Queued
from techjobradar.alerts.telegram import Message
from techjobradar.connectors import CONNECTORS
from techjobradar.load.loader import load_envelope

T0 = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)
RUN_ID = "20261202T150000Z"


def load_jobs(db: psycopg.Connection, count: int) -> list[int]:
    """Load Acme's Greenhouse board with `count` postings; return their job_ids."""
    jobs = [
        {
            "id": number,
            "title": "Software Engineer Intern",
            "location": {"name": "Toronto, ON"},
            "absolute_url": f"https://job-boards.greenhouse.io/acme/jobs/{number}",
        }
        for number in range(1, count + 1)
    ]
    load_envelope(
        db,
        {
            "run_id": RUN_ID,
            "company": "Acme",
            "source": "greenhouse",
            "token": "acme",
            "url": CONNECTORS["greenhouse"].list_url("acme"),
            "fetched_at": T0.isoformat(),
            "status": "success",
            "http_status": 200,
            "job_count": count,
            "error": None,
            "payload": {"jobs": jobs, "meta": {"total": count}},
        },
    )
    return sorted(job.job_id for job in pending_jobs(db))


def two_messages(job_ids: list[int]) -> list[Message]:
    """Split the postings into two messages, as build_messages would for a long list."""
    return [
        Message(text="part 1", job_ids=tuple(job_ids[:2])),
        Message(text="part 2", job_ids=tuple(job_ids[2:])),
    ]


class BrokenOutbox(LocalOutbox):
    """A local outbox whose second put fails, like S3 refusing a write halfway through."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.puts = 0

    def put(self, name: str, message: Message) -> None:
        self.puts += 1
        if self.puts == 2:
            raise OSError("outbox unavailable")
        super().put(name, message)


def test_queuing_records_the_postings_and_fills_the_outbox(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    job_ids = load_jobs(db, 3)
    outbox = LocalOutbox(tmp_path)

    queue_and_record(db, outbox, two_messages(job_ids), run_id=RUN_ID, queued_at=T0)

    assert pending_jobs(db) == []  # every posting is recorded, so none is queued again
    names = [f"{RUN_ID}-001-{job_ids[0]}", f"{RUN_ID}-002-{job_ids[2]}"]
    assert [item.name for item in outbox.pending()] == names
    assert [item.message for item in outbox.pending()] == two_messages(job_ids)


def test_two_runs_in_the_same_second_queue_under_different_names(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    first, second = load_jobs(db, 2)
    outbox = LocalOutbox(tmp_path)

    # Run ids count whole seconds, so two quick runs can share one.
    queue_and_record(db, outbox, [Message("a", (first,))], run_id=RUN_ID, queued_at=T0)
    queue_and_record(db, outbox, [Message("b", (second,))], run_id=RUN_ID, queued_at=T0)

    assert [item.message.text for item in outbox.pending()] == ["a", "b"]


def test_queuing_the_same_postings_twice_is_refused_before_the_outbox(
    db: psycopg.Connection, tmp_path: Path
) -> None:
    job_ids = load_jobs(db, 3)
    outbox = LocalOutbox(tmp_path)
    queue_and_record(db, outbox, two_messages(job_ids), run_id=RUN_ID, queued_at=T0)

    # A second run that read the same pending postings, as two runs at once could.
    with pytest.raises(psycopg.errors.UniqueViolation):
        queue_and_record(db, outbox, two_messages(job_ids), run_id="20261202T160000Z", queued_at=T0)

    assert len(outbox.pending()) == 2  # the first run's messages only


def test_an_outbox_failure_rolls_back_the_records(db: psycopg.Connection, tmp_path: Path) -> None:
    job_ids = load_jobs(db, 3)

    with pytest.raises(OSError, match="outbox unavailable"):
        queue_and_record(
            db, BrokenOutbox(tmp_path), two_messages(job_ids), run_id=RUN_ID, queued_at=T0
        )

    # No posting is recorded, so the next run queues them all again. Part 1 did reach the
    # outbox and will be delivered too: a duplicate, never a lost alert.
    assert sorted(job.job_id for job in pending_jobs(db)) == job_ids
    assert db.execute("SELECT count(*) FROM ops.alerts_sent").fetchone() == (0,)


def test_delivery_sends_in_order_and_marks_each_sent(tmp_path: Path) -> None:
    outbox = LocalOutbox(tmp_path)
    outbox.put(f"{RUN_ID}-002", Message(text="second", job_ids=(2,)))
    outbox.put(f"{RUN_ID}-001", Message(text="first", job_ids=(1,)))
    sent: list[str] = []

    assert deliver(outbox, lambda item: sent.append(item.message.text)) == 2

    assert sent == ["first", "second"]
    assert outbox.pending() == []


def test_a_failed_send_stays_pending_with_the_ones_after_it(tmp_path: Path) -> None:
    outbox = LocalOutbox(tmp_path)
    for part in (1, 2, 3):
        outbox.put(f"{RUN_ID}-00{part}", Message(text=f"part {part}", job_ids=(part,)))
    sent: list[str] = []

    def telegram_down_at_part_2(item: Queued) -> None:
        if item.message.text == "part 2":
            raise ConnectionError("Telegram is down")
        sent.append(item.message.text)

    with pytest.raises(ConnectionError):
        deliver(outbox, telegram_down_at_part_2)

    assert sent == ["part 1"]
    assert [item.name for item in outbox.pending()] == [f"{RUN_ID}-002", f"{RUN_ID}-003"]

    # The next delivery, with Telegram back, sends the rest in order.
    assert deliver(outbox, lambda item: sent.append(item.message.text)) == 2
    assert sent == ["part 1", "part 2", "part 3"]


def test_an_empty_outbox_delivers_nothing(tmp_path: Path) -> None:
    assert deliver(LocalOutbox(tmp_path), lambda item: None) == 0


def test_an_alert_names_the_employer_not_the_simplify_list(db: psycopg.Connection) -> None:
    posting = {
        "id": "s1",
        "title": "Software Engineer Intern",
        "url": "https://acmebank.wd3.myworkdayjobs.com/External/job/Toronto/Intern_R1",
        "company_name": "Acme Bank",
        "locations": ["Toronto, ON, Canada"],
        "active": True,
        "is_visible": True,
        "date_posted": 1784073600,
    }
    load_envelope(
        db,
        {
            "run_id": RUN_ID,
            "company": "SimplifyJobs internships",
            "source": "simplify",
            "token": "Summer2027-Internships",
            "url": CONNECTORS["simplify"].list_url("Summer2027-Internships"),
            "fetched_at": T0.isoformat(),
            "status": "success",
            "http_status": 200,
            "job_count": 1,
            "error": None,
            "payload": [posting],
        },
    )
    load_jobs(db, 1)  # and one Greenhouse posting, whose board is its employer

    assert sorted(job.company for job in pending_jobs(db)) == ["Acme", "Acme Bank"]
