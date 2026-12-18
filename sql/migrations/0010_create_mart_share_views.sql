-- "Where are the jobs?" and "Remote or not?" (Step 8, PLAN.md §4.1, docs/metrics.md): open
-- postings per region and per workplace type, each with its share of all open postings.
--
-- Two rules from CLAUDE.md rule 10:
-- - A share is total ÷ total: the group's postings divided by all open postings, never an
--   average of other shares. sum(...) OVER () is a window over the whole result, so every row
--   sees the grand total next to its own count, without a second query.
-- - A share needs at least 10 postings under it. With fewer open postings in all, the share is
--   NULL and the page says "not enough data". Counts are exact and always shown.
--
-- Every category is listed, zeros included, in a fixed order (sort_order), so the page always
-- shows the same rows in the same place. The categories come from a VALUES list, and the counts
-- join onto it. The lists name every value mart.open_jobs can produce, which a test checks.

CREATE VIEW mart.open_by_region AS
WITH regions (region, sort_order) AS (
    VALUES ('Ontario', 1), ('Rest of Canada', 2), ('Remote for Canada', 3),
           ('Outside Canada', 4), ('Unknown', 5)
),
counts AS (
    SELECT region, count(*) AS open_postings FROM mart.open_jobs GROUP BY region
)
SELECT
    r.region,
    r.sort_order,
    COALESCE(c.open_postings, 0) AS open_postings,
    CASE
        WHEN sum(COALESCE(c.open_postings, 0)) OVER () >= 10
        THEN COALESCE(c.open_postings, 0) / sum(COALESCE(c.open_postings, 0)) OVER ()
    END AS share
FROM regions AS r
LEFT JOIN counts AS c USING (region);

COMMENT ON VIEW mart.open_by_region IS
    'Open postings per region, with their share of all open postings (docs/metrics.md, '
    '"Where are the jobs?"). One row per region, zeros included.';
COMMENT ON COLUMN mart.open_by_region.region IS
    'Ontario, Rest of Canada, Remote for Canada, Outside Canada or Unknown (mart.open_jobs.region).';
COMMENT ON COLUMN mart.open_by_region.sort_order IS 'The order to show the regions in, from 1.';
COMMENT ON COLUMN mart.open_by_region.open_postings IS 'Open postings in this region.';
COMMENT ON COLUMN mart.open_by_region.share IS
    'open_postings ÷ all open postings, from 0 to 1. NULL when there are fewer than 10 open '
    'postings in all: "not enough data" (CLAUDE.md rule 10).';

CREATE VIEW mart.open_by_workplace AS
WITH workplaces (workplace, sort_order) AS (
    VALUES ('remote', 1), ('hybrid', 2), ('onsite', 3), ('not stated', 4)
),
counts AS (
    SELECT workplace, count(*) AS open_postings FROM mart.open_jobs GROUP BY workplace
)
SELECT
    w.workplace,
    w.sort_order,
    COALESCE(c.open_postings, 0) AS open_postings,
    CASE
        WHEN sum(COALESCE(c.open_postings, 0)) OVER () >= 10
        THEN COALESCE(c.open_postings, 0) / sum(COALESCE(c.open_postings, 0)) OVER ()
    END AS share
FROM workplaces AS w
LEFT JOIN counts AS c USING (workplace);

COMMENT ON VIEW mart.open_by_workplace IS
    'Open postings per workplace type, with their share of all open postings (docs/metrics.md, '
    '"Remote or not?"). One row per type, zeros included.';
COMMENT ON COLUMN mart.open_by_workplace.workplace IS
    'remote, hybrid, onsite or not stated (mart.open_jobs.workplace).';
COMMENT ON COLUMN mart.open_by_workplace.sort_order IS 'The order to show the types in, from 1.';
COMMENT ON COLUMN mart.open_by_workplace.open_postings IS 'Open postings of this type.';
COMMENT ON COLUMN mart.open_by_workplace.share IS
    'open_postings ÷ all open postings, from 0 to 1. NULL when there are fewer than 10 open '
    'postings in all: "not enough data" (CLAUDE.md rule 10).';
