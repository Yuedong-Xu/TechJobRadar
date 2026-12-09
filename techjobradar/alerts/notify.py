"""Alert each new matching posting once, recording it in ops.alerts_sent (CLAUDE.md rule 4).

A posting is new until it has been alerted: open, and without a row in ops.alerts_sent for
the channel. So the first run alerts every posting that matches today, later runs alert only
what appeared since, and a posting that closes and reopens is not alerted again.

An alert goes out in two halves, joined by an outbox (alerts/outbox.py), because on AWS the
database and the internet are reachable from different Lambdas (PLAN.md §2 decision 5):

    queue_and_record: BEGIN -> INSERT the rows -> put the messages in the outbox -> COMMIT
    deliver:          send each pending message, oldest first -> mark it sent

- If a send fails, the message stays pending and the next delivery sends it. Its postings
  are already recorded, so they are never queued twice. No alert is lost.
- If another run queues the same postings at the same moment, its INSERT waits for this
  transaction to end, then fails on the primary key before it puts anything in the outbox.
- Exactly once is impossible with an outside service. A message is sent again if Telegram
  accepted it but its answer was lost, if marking it sent failed, or if COMMIT failed after
  the put. Every failure ends in a duplicate, never in a lost alert. For a job search, a
  rare duplicate is the smaller harm.
"""

from collections.abc import Callable
from datetime import datetime

import psycopg
from psycopg.rows import class_row

from techjobradar.alerts.outbox import Outbox, Queued, item_name
from techjobradar.alerts.rules import OpenJob
from techjobradar.alerts.telegram import Message

CHANNEL = "telegram"

# Open postings without a row for the channel, newest posted first. NOT EXISTS is an anti-join:
# keep the postings for which no matching alert row exists. The column names are OpenJob's
# fields, so each row becomes an OpenJob. A simplify board holds many employers, so the
# posting's own company_name comes first; on every other source the board is the employer.
PENDING_JOBS = """
    SELECT j.job_id, COALESCE(j.company_name, c.name) AS company, j.title, j.location,
           j.url, j.posted_at, j.in_canada, j.in_ontario, j.remote
    FROM core.jobs AS j
    JOIN core.companies AS c USING (company_id)
    WHERE j.status = 'open'
      AND NOT EXISTS (
          SELECT 1 FROM ops.alerts_sent AS a
          WHERE a.job_id = j.job_id AND a.channel = %s
      )
    ORDER BY j.posted_at DESC NULLS LAST, company, j.title, j.job_id
"""

RECORD_SENT = "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, %s, %s)"


def pending_jobs(conn: psycopg.Connection, channel: str = CHANNEL) -> list[OpenJob]:
    """Return every open posting not sent on the channel yet, newest posted first."""
    with conn.cursor(row_factory=class_row(OpenJob)) as cursor:
        return cursor.execute(PENDING_JOBS, (channel,)).fetchall()


def queue_and_record(
    conn: psycopg.Connection,
    outbox: Outbox,
    messages: list[Message],
    *,
    run_id: str,
    queued_at: datetime,
    channel: str = CHANNEL,
) -> None:
    """Record every message's postings and put the messages in the outbox, in one transaction.

    The order inside the transaction matters:

        BEGIN -> INSERT every row -> put every message in the outbox -> COMMIT

    - All INSERTs come first, so a run that clashes with another one queuing the same postings
      fails on the primary key before it has put anything in the outbox.
    - The messages are put before COMMIT. If a put fails, the rows roll back and the postings
      stay pending for the next run. If COMMIT fails after the puts, the messages are delivered
      anyway and the next run queues those postings again: a duplicate, never a lost alert.

    conn must be in autocommit mode, so transaction() is a real transaction. The messages are
    named <run_id>-001-<job_id>, -002-<job_id> and so on, so they are delivered in order.
    """
    rows = [(job_id, channel, queued_at) for message in messages for job_id in message.job_ids]
    with conn.transaction():
        with conn.cursor() as cursor:
            cursor.executemany(RECORD_SENT, rows)
        for part, message in enumerate(messages, start=1):
            outbox.put(item_name(run_id, part, message), message)


def deliver(outbox: Outbox, send: Callable[[Queued], None]) -> int:
    """Send every pending message in name order, marking each sent once send returns.

    Stops at the first message send raises on, and the error goes to the caller: that message
    and the ones after it stay pending for the next delivery, so they still go out in order.
    Returns how many messages were sent. Needs no database, so it can run where only the
    internet is reachable.
    """
    sent = 0
    for item in outbox.pending():
        send(item)
        outbox.mark_sent(item.name)  # if this fails, the message is sent again: a duplicate
        sent += 1
    return sent
