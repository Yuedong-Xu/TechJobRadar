-- What the latest fetch of each board found (Step 8, PLAN.md §3), for the dashboard's Health
-- page: which boards failed, which are gone (404), which are fine.
--
-- Until now a failed fetch left no trace in the database: the loader only moved last_run_id.
-- These two columns hold the latest fetch only (current state, no history, PLAN.md §2
-- decision 3). They store the fetch as the raw file states it; the dashboard derives its own
-- labels, such as "suspicious empty" (from empty_since) or "stale", in mart views.
--
-- NULL means the board hasn't been loaded since this migration. Its next load fills both,
-- like the location columns of 0003. A file skipped as already loaded writes nothing, so an
-- older file can never overwrite a newer status.
ALTER TABLE core.companies
    ADD COLUMN last_status text
        CHECK (last_status IN ('success', 'empty', 'failed', 'not_found')),
    ADD COLUMN last_fetched_at timestamptz;

COMMENT ON COLUMN core.companies.last_status IS
    'Status of the latest fetch loaded for this board, as its raw file states it: success, '
    'empty, failed or not_found (HTTP 404). NULL: not loaded since migration 0007.';
COMMENT ON COLUMN core.companies.last_fetched_at IS
    'Fetch time of the latest run loaded for this board (the run in last_run_id), failed '
    'fetches included. NULL: not loaded since migration 0007.';
