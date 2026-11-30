"""Send each new matching posting once, and record it in ops.alerts_sent (CLAUDE.md rule 4).

A posting is new until it has been sent: open, and without a row in ops.alerts_sent for the
channel. So the first run sends every posting that matches today, later runs send only what
appeared since, and a posting that closes and reopens is not sent again.

Each message is sent in one transaction:

    BEGIN -> INSERT one row per posting in the message -> send the message -> COMMIT

- If the send fails, the transaction rolls back: the postings stay unsent, and the next run
  sends them. No alert is lost.
- If another run sends the same postings at the same moment, its INSERT waits for this
  transaction to end, then fails on the primary key, so it doesn't send them a second time.
- Exactly once is impossible with an outside service. If Telegram accepted a message but its
  answer was lost, or the process died between that answer and COMMIT, the next run sends
  the message again. The other order, COMMIT first and send after, would lose the alerts
  instead whenever Telegram is down. For a job search, a rare duplicate is the smaller harm.
"""

from collections.abc import Callable
from datetime import datetime

import psycopg
from psycopg.rows import class_row

from techjobradar.alerts.rules import OpenJob
from techjobradar.alerts.telegram import Message

CHANNEL = "telegram"

# Open postings without a row for the channel, newest posted first. NOT EXISTS is an anti-join:
# keep the postings for which no matching alert row exists. The column names are OpenJob's
# fields, so each row becomes an OpenJob.
PENDING_JOBS = """
    SELECT j.job_id, c.name AS company, j.title, j.location, j.url, j.posted_at,
           j.in_canada, j.in_ontario, j.remote
    FROM core.jobs AS j
    JOIN core.companies AS c USING (company_id)
    WHERE j.status = 'open'
      AND NOT EXISTS (
          SELECT 1 FROM ops.alerts_sent AS a
          WHERE a.job_id = j.job_id AND a.channel = %s
      )
    ORDER BY j.posted_at DESC NULLS LAST, c.name, j.title, j.job_id
"""

RECORD_SENT = "INSERT INTO ops.alerts_sent (job_id, channel, sent_at) VALUES (%s, %s, %s)"


def pending_jobs(conn: psycopg.Connection, channel: str = CHANNEL) -> list[OpenJob]:
    """Return every open posting not sent on the channel yet, newest posted first."""
    with conn.cursor(row_factory=class_row(OpenJob)) as cursor:
        return cursor.execute(PENDING_JOBS, (channel,)).fetchall()


def send_and_record(
    conn: psycopg.Connection,
    message: Message,
    send: Callable[[str], None],
    *,
    sent_at: datetime,
    channel: str = CHANNEL,
) -> None:
    """Record the message's postings as sent, and send it, in one transaction.

    conn must be in autocommit mode (connect(autocommit=True)), so transaction() is a real
    transaction. If send raises, the rows are rolled back and the error goes to the caller.
    """
    rows = [(job_id, channel, sent_at) for job_id in message.job_ids]
    with conn.transaction():
        with conn.cursor() as cursor:
            cursor.executemany(RECORD_SENT, rows)
        send(message.text)
