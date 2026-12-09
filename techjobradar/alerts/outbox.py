"""The alert outbox: messages queued for sending, kept until the channel accepts them.

Recording an alert needs the database and sending it needs the internet. On AWS no single
Lambda has both without a NAT gateway (PLAN.md §2), so the two halves meet here:

    queue:   in the database's transaction, record the postings and put the message here
    deliver: later, send each message here and mark it sent only after the channel accepted it

An item stays pending until it is marked sent, so a failed send is tried again by the next
delivery, and nothing is lost. This is the "transactional outbox" pattern.

A local outbox is a folder, used by `make alert`; Step 6 adds one on S3 with the same methods.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from techjobradar.alerts.telegram import Message

OUTBOX_DIR = Path(__file__).resolve().parents[2] / "data" / "outbox"


@dataclass(frozen=True)
class Queued:
    """One queued message: its name in the outbox, and the message itself."""

    name: str
    message: Message


class Outbox(Protocol):
    """Where queued messages wait. Names sort in the order the messages must be sent.

    Every method raises OSError when the outbox can't be reached (FileExistsError, a kind of
    OSError, for a name already used), so callers handle a folder and S3 the same way.
    """

    def put(self, name: str, message: Message) -> None:
        """Queue a message under a new name; raise if the name is already used."""
        ...

    def pending(self) -> list[Queued]:
        """Return every message not marked sent yet, in name order."""
        ...

    def mark_sent(self, name: str) -> None:
        """Move a message out of the pending ones, once the channel has accepted it."""
        ...


def item_name(run_id: str, part: int, message: Message) -> str:
    """Return the outbox name of a run's part-th message, such as 20261130T150000Z-001-42.

    The run id comes first and the part is zero-padded, so names sort oldest run first and,
    within a run, in message order. The message's first job_id comes last: run ids count
    whole seconds, so two runs can share one, but never a posting (ops.alerts_sent's primary
    key), so their names differ.
    """
    return f"{run_id}-{part:03d}-{message.job_ids[0]}"


def to_json(message: Message) -> bytes:
    """Return a message as the JSON bytes an outbox stores."""
    return json.dumps(
        {"text": message.text, "job_ids": list(message.job_ids)}, ensure_ascii=False
    ).encode("utf-8")


def from_json(data: bytes) -> Message:
    """Return the message stored as JSON bytes."""
    item = json.loads(data)
    return Message(text=item["text"], job_ids=tuple(item["job_ids"]))


class LocalOutbox:
    """An outbox in a folder: <root>/pending/<name>.json, moved to <root>/sent/ once sent."""

    def __init__(self, root: Path = OUTBOX_DIR) -> None:
        self.pending_dir = root / "pending"
        self.sent_dir = root / "sent"

    def put(self, name: str, message: Message) -> None:
        """Write the message to pending/; raise FileExistsError if the name is already used.

        It is written to a temporary file and renamed into place, so a crash halfway never
        leaves a half-written message for delivery to choke on.
        """
        self.pending_dir.mkdir(parents=True, exist_ok=True)
        final = self.pending_dir / f"{name}.json"
        if final.exists() or (self.sent_dir / f"{name}.json").exists():
            raise FileExistsError(f"outbox item {name} already exists")
        partial = self.pending_dir / f".{name}.partial"
        partial.write_bytes(to_json(message))
        partial.rename(final)

    def pending(self) -> list[Queued]:
        """Return every message in pending/, in name order."""
        if not self.pending_dir.exists():
            return []
        paths = sorted(self.pending_dir.glob("*.json"))  # skips the hidden .partial files
        return [Queued(path.stem, from_json(path.read_bytes())) for path in paths]

    def mark_sent(self, name: str) -> None:
        """Move the message from pending/ to sent/. A rename, so it is all or nothing."""
        self.sent_dir.mkdir(parents=True, exist_ok=True)
        (self.pending_dir / f"{name}.json").rename(self.sent_dir / f"{name}.json")
