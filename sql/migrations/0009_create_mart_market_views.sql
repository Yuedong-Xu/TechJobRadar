-- The Market page's counts (Step 8, PLAN.md §4.1; definitions in docs/metrics.md). Every count
-- is built on mart.open_jobs, so "open", "new this week" and "for me" mean the same thing on
-- every page. Counts are exact and always shown; only shares need 10 or more postings
-- (CLAUDE.md rule 10), and those come in the next migration.

-- The headline numbers, in one row. count(*) FILTER (WHERE ...) is a conditional aggregate: one
-- pass over the rows computes several counts, each over the rows its condition keeps. An
-- aggregate with no GROUP BY always returns exactly one row, so an empty database gives zeros
-- rather than no row at all.
CREATE VIEW mart.market_summary AS
SELECT
    count(*) AS open_postings,
    count(*) FILTER (WHERE is_new) AS new_this_week,
    count(*) FILTER (WHERE for_me) AS for_me,
    count(*) FILTER (WHERE for_me AND is_new) AS for_me_new_this_week,
    (SELECT max(last_seen_at) FROM core.jobs) AS data_as_of
FROM mart.open_jobs;

COMMENT ON VIEW mart.market_summary IS
    'The Market page''s headline numbers, in one row (docs/metrics.md).';
COMMENT ON COLUMN mart.market_summary.open_postings IS 'Open postings (rows of mart.open_jobs).';
COMMENT ON COLUMN mart.market_summary.new_this_week IS
    'Open postings that are new this week (mart.open_jobs.is_new).';
COMMENT ON COLUMN mart.market_summary.for_me IS
    'Open postings that match my alert rules (mart.open_jobs.for_me).';
COMMENT ON COLUMN mart.market_summary.for_me_new_this_week IS
    'Open postings that match my alert rules and are new this week.';
COMMENT ON COLUMN mart.market_summary.data_as_of IS
    'Fetch time of the latest run that saw any posting: how fresh the numbers are. NULL when '
    'nothing is loaded.';

-- Open postings per employer, for "Who is hiring most?". The API sorts and keeps the top 20;
-- the view keeps every employer so a hand-written query can check any of them.
CREATE VIEW mart.open_by_company AS
SELECT
    company,
    count(*) AS open_postings,
    count(*) FILTER (WHERE in_canada) AS open_in_canada
FROM mart.open_jobs
GROUP BY company;

COMMENT ON VIEW mart.open_by_company IS
    'Open postings per employer (docs/metrics.md, "Who is hiring most?"). The dashboard shows '
    'the top 20 by open_postings.';
COMMENT ON COLUMN mart.open_by_company.company IS
    'The employer (mart.open_jobs.company). Employers on two boards with the same name count '
    'together.';
COMMENT ON COLUMN mart.open_by_company.open_postings IS 'Its open postings, anywhere.';
COMMENT ON COLUMN mart.open_by_company.open_in_canada IS
    'Of those, the ones in Canada or remote for Canada (in_canada).';
