"""Prove the local outbox keeps messages until they are marked sent, in the order queued."""

from pathlib import Path

import pytest

from techjobradar.alerts.outbox import LocalOutbox, from_json, item_name, to_json
from techjobradar.alerts.telegram import Message

FIRST = Message(text="<b>TechJobRadar</b>: 2 new postings (1/2)", job_ids=(3, 1))
SECOND = Message(text="<b>TechJobRadar</b>: 2 new postings (2/2) — café", job_ids=(7,))


def test_names_sort_by_run_then_part() -> None:
    names = [item_name("20261130T150000Z", 10, SECOND), item_name("20261130T150000Z", 2, FIRST)]
    names.append(item_name("20261130T140000Z", 1, SECOND))

    assert sorted(names) == [
        "20261130T140000Z-001-7",
        "20261130T150000Z-002-3",
        "20261130T150000Z-010-7",
    ]


def test_a_message_survives_the_round_trip() -> None:
    assert from_json(to_json(SECOND)) == SECOND  # non-ASCII text and job id order kept


def test_messages_wait_in_order_until_marked_sent(tmp_path: Path) -> None:
    outbox = LocalOutbox(tmp_path)
    outbox.put("run-002", SECOND)
    outbox.put("run-001", FIRST)

    assert [(item.name, item.message) for item in outbox.pending()] == [
        ("run-001", FIRST),
        ("run-002", SECOND),
    ]

    outbox.mark_sent("run-001")

    assert [item.name for item in outbox.pending()] == ["run-002"]
    assert (tmp_path / "sent" / "run-001.json").exists()


def test_an_empty_outbox_has_nothing_pending(tmp_path: Path) -> None:
    assert LocalOutbox(tmp_path / "never-created").pending() == []


def test_a_name_is_used_once_even_after_sending(tmp_path: Path) -> None:
    outbox = LocalOutbox(tmp_path)
    outbox.put("run-001", FIRST)

    with pytest.raises(FileExistsError):
        outbox.put("run-001", SECOND)  # still pending
    outbox.mark_sent("run-001")
    with pytest.raises(FileExistsError):
        outbox.put("run-001", SECOND)  # already sent


def test_a_half_written_item_is_not_delivered(tmp_path: Path) -> None:
    outbox = LocalOutbox(tmp_path)
    outbox.put("run-001", FIRST)
    (tmp_path / "pending" / ".run-002.partial").write_bytes(b'{"text": "cut off')

    assert [item.name for item in outbox.pending()] == ["run-001"]
