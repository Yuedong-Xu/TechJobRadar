"""The alert outbox on S3: outbox/<name>.json, moved to outbox-sent/<name>.json once sent.

The same three methods as the local outbox (alerts/outbox.py), so queuing and delivery don't
know where it lives. The "load" Lambda puts messages here through the VPC's S3 gateway
endpoint, and the "notify" Lambda delivers them from outside the VPC.

Two S3 facts it relies on (S3 User Guide):
- A PUT is atomic: readers see the whole object or none of it, so there is no .partial step.
- A PUT with If-None-Match: * fails with 412 if the key exists, so a name is used once even
  if two runs try it at the same moment.
S3 has no rename, so mark_sent copies the object and then deletes the original. If the delete
fails, the message is pending and sent at once, and the next delivery sends it again: a
duplicate, never a lost alert.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from techjobradar.alerts.outbox import Queued, from_json, to_json
from techjobradar.alerts.telegram import Message

PENDING_PREFIX = "outbox/"
SENT_PREFIX = "outbox-sent/"


class S3Outbox:
    """An outbox in an S3 bucket. s3 is a boto3 S3 client."""

    def __init__(self, s3: Any, bucket: str) -> None:
        self.s3 = s3
        self.bucket = bucket

    def put(self, name: str, message: Message) -> None:
        """Write the message to outbox/; raise FileExistsError if the name is already used."""
        with _as_os_error(f"put {name}"):
            if self._exists(f"{SENT_PREFIX}{name}.json"):
                raise FileExistsError(f"outbox item {name} was already sent")
            try:
                self.s3.put_object(
                    Bucket=self.bucket,
                    Key=f"{PENDING_PREFIX}{name}.json",
                    Body=to_json(message),
                    ContentType="application/json",
                    IfNoneMatch="*",  # create only: 412 if the key exists
                )
            except ClientError as error:
                if _code(error) == "PreconditionFailed":
                    raise FileExistsError(f"outbox item {name} already exists") from error
                raise

    def pending(self) -> list[Queued]:
        """Return every message in outbox/, in name order."""
        with _as_os_error("list pending"):
            keys = []
            paginator = self.s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=self.bucket, Prefix=PENDING_PREFIX):
                keys += [item["Key"] for item in page.get("Contents", [])]
            items = []
            for key in sorted(key for key in keys if key.endswith(".json")):
                body = self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()
                name = key.removeprefix(PENDING_PREFIX).removesuffix(".json")
                items.append(Queued(name, from_json(body)))
            return items

    def mark_sent(self, name: str) -> None:
        """Move the message from outbox/ to outbox-sent/: a copy, then a delete."""
        pending_key = f"{PENDING_PREFIX}{name}.json"
        with _as_os_error(f"mark {name} sent"):
            self.s3.copy_object(
                Bucket=self.bucket,
                Key=f"{SENT_PREFIX}{name}.json",
                CopySource={"Bucket": self.bucket, "Key": pending_key},
            )
            self.s3.delete_object(Bucket=self.bucket, Key=pending_key)

    def _exists(self, key: str) -> bool:
        """Return whether the key exists. head_object answers 404 for a missing key."""
        try:
            self.s3.head_object(Bucket=self.bucket, Key=key)
        except ClientError as error:
            if _code(error) in ("404", "NoSuchKey"):
                return False
            raise
        return True


def _code(error: ClientError) -> str:
    """Return the error code S3 answered with, such as NoSuchKey or PreconditionFailed."""
    return str(error.response.get("Error", {}).get("Code", ""))


@contextmanager
def _as_os_error(action: str) -> Iterator[None]:
    """Turn an S3 or network error into OSError, as the Outbox protocol promises."""
    try:
        yield
    except OSError:
        raise
    except (ClientError, BotoCoreError) as error:
        raise OSError(f"S3 outbox: could not {action}: {error}") from error
