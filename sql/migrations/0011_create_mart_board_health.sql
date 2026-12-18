-- The Health page (Step 8, PLAN.md §5 Phase 3): one row per tracked board, saying whether its
-- latest fetch went well. It reads the facts the loader stores (last_status, last_fetched_at
-- from migration 0007; empty_since) and turns them into one label, health.
--
-- health is decided in this order; the first that fits wins:
--   unknown           not loaded since migration 0007, so there is no status yet;
--   stale             its latest fetch is 3 or more hours older than the newest fetch of any
--                     board: the hourly runs no longer include it (most likely it left the
--                     watchlist, and its postings will stay open until it is dealt with).
--                     3 hours matches the freshness alarm, tjr-no-load-3h;
--   failed            the latest fetch failed (network error, 5xx, an unexpected body);
--   not_found         the latest fetch got HTTP 404: the board moved or closed;
--   suspicious_empty  the latest fetch was empty while 5 or more postings were open, less than
--                     24 hours ago: nothing is closed yet (CLAUDE.md rule 3). The 24 hours is
--                     the loader's SUSPICIOUS_HOLD; after it the empty is believed, and the
--                     loader keeps empty_since set until postings return, hence the check;
--   empty             the latest fetch was empty, and believed (or the board had few postings);
--   ok                the latest fetch returned postings.
CREATE VIEW mart.board_health AS
WITH open_counts AS (
    SELECT company_id, count(*) AS open_postings
    FROM core.jobs
    WHERE status = 'open'
    GROUP BY company_id
),
boards AS (
    SELECT
        c.*,
        COALESCE(o.open_postings, 0) AS open_postings,
        max(c.last_fetched_at) OVER () AS newest_fetch
    FROM core.companies AS c
    LEFT JOIN open_counts AS o USING (company_id)
)
SELECT
    company_id AS board_id,
    name,
    source,
    board_token,
    last_status,
    last_fetched_at,
    empty_since,
    open_postings,
    CASE
        WHEN last_status IS NULL THEN 'unknown'
        WHEN last_fetched_at <= newest_fetch - interval '3 hours' THEN 'stale'
        WHEN last_status = 'failed' THEN 'failed'
        WHEN last_status = 'not_found' THEN 'not_found'
        WHEN last_status = 'empty' AND empty_since IS NOT NULL
             AND last_fetched_at - empty_since < interval '24 hours' THEN 'suspicious_empty'
        WHEN last_status = 'empty' THEN 'empty'
        ELSE 'ok'
    END AS health
FROM boards;

COMMENT ON VIEW mart.board_health IS
    'One row per tracked board: what its latest fetch found, as one label (health) for the '
    'Health page.';
COMMENT ON COLUMN mart.board_health.board_id IS 'The board (core.companies.company_id).';
COMMENT ON COLUMN mart.board_health.name IS
    'The company name from the watchlist (for simplify, the list''s name).';
COMMENT ON COLUMN mart.board_health.source IS 'greenhouse, lever, ashby or simplify.';
COMMENT ON COLUMN mart.board_health.board_token IS 'The board''s name on its ATS.';
COMMENT ON COLUMN mart.board_health.last_status IS
    'The latest fetch''s status as its raw file states it: success, empty, failed, not_found. '
    'NULL: not loaded since migration 0007.';
COMMENT ON COLUMN mart.board_health.last_fetched_at IS 'When the latest fetch ran.';
COMMENT ON COLUMN mart.board_health.empty_since IS
    'When the board first came back empty with 5 or more postings open; NULL otherwise.';
COMMENT ON COLUMN mart.board_health.open_postings IS 'Its open postings now.';
COMMENT ON COLUMN mart.board_health.health IS
    'One of: ok, empty, suspicious_empty, not_found, failed, stale, unknown. Decided in the '
    'order given in migration 0011.';
