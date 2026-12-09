-- Alerts now go out through an outbox (Step 6, techjobradar/alerts/notify.py, PLAN.md §2
-- decision 5). No table or column changes; only the meaning of a row, which 0004 described as
-- "written in the same transaction that sends". Now:
--
-- A row is written in the same transaction that puts its message in the outbox, before the
-- message is sent. So a row means "alerted, or waiting in the outbox to be sent": a failed
-- send leaves the row and the message pending, and the next delivery sends it. The posting is
-- never queued twice.
--
-- The descriptions are stored in the catalog, so `\d+ ops.alerts_sent` shows them.
COMMENT ON TABLE ops.alerts_sent IS
    'One row per posting alerted on a channel (CLAUDE.md rule 4). Written when its message is '
    'queued in the outbox, in the same transaction; the outbox delivers it afterwards.';
COMMENT ON COLUMN ops.alerts_sent.job_id IS 'The posting alerted (core.jobs).';
COMMENT ON COLUMN ops.alerts_sent.channel IS 'Where it is alerted: telegram.';
COMMENT ON COLUMN ops.alerts_sent.sent_at IS
    'When the message announcing it was queued in the outbox, not when Telegram accepted it. '
    'A failed send is retried by a later delivery.';
