-- Every alert sent (CLAUDE.md rule 4, PLAN.md §2 decision 5): one row per posting per channel.
--
-- The primary key makes the database itself refuse a second alert for the same posting on the
-- same channel. A row is written in the same transaction that sends its message
-- (techjobradar/alerts/notify.py), so it commits only if the channel accepted the message:
-- a failed send leaves no row, and the next run tries again.
CREATE TABLE ops.alerts_sent (
    job_id  bigint      NOT NULL REFERENCES core.jobs (job_id),
    channel text        NOT NULL,  -- where it was sent: telegram
    sent_at timestamptz NOT NULL,  -- when the message announcing it was sent
    PRIMARY KEY (job_id, channel)
);
