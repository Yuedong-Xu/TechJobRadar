-- Hand-written check of the dashboard's Market numbers (PLAN.md Step 8: "its counts match a
-- hand-written query"). Run it with `make check-counts` and compare with the Market page or
-- GET /api/market.
--
-- These queries read core.* and ops.* only, never the mart views, and write each rule of
-- docs/metrics.md a second, independent way: the regions with five separate WHERE clauses
-- instead of the view's ordered CASE, a board's first load with GROUP BY instead of a window.
-- If the views and these queries agree, both are very likely right.
--
-- Each query starts with a "-- check: <name>" line (techjobradar/api/checks.py reads them).
-- The tests run every one against a known database and compare it with the API; on AWS, the
-- api Lambda runs them on RDS when invoked with {"check_counts": true} (docs/runbook.md).
--
-- Read-only: only SELECTs.

-- check: summary
SELECT
    count(*) AS open_postings,
    count(*) FILTER (
        WHERE j.first_seen_at > f.first_load AND j.first_seen_at >= now() - interval '7 days'
    ) AS new_this_week,
    count(*) FILTER (WHERE a.job_id IS NOT NULL) AS for_me,
    count(*) FILTER (
        WHERE a.job_id IS NOT NULL
          AND j.first_seen_at > f.first_load AND j.first_seen_at >= now() - interval '7 days'
    ) AS for_me_new_this_week
FROM core.jobs AS j
JOIN (
    SELECT company_id, min(first_seen_at) AS first_load FROM core.jobs GROUP BY company_id
) AS f USING (company_id)
LEFT JOIN ops.alerts_sent AS a ON a.job_id = j.job_id AND a.channel = 'telegram'
WHERE j.status = 'open';

-- check: top_companies
SELECT
    COALESCE(j.company_name, c.name) AS company,
    count(*) AS open_postings,
    count(*) FILTER (WHERE j.in_canada) AS open_in_canada
FROM core.jobs AS j
JOIN core.companies AS c USING (company_id)
WHERE j.status = 'open'
GROUP BY 1
ORDER BY open_postings DESC, open_in_canada DESC, company
LIMIT 20;

-- check: regions
-- Without ORDER BY, SQL promises no order, not even for UNION ALL; the page's order is fixed.
SELECT region, open_postings FROM (
SELECT 'Ontario' AS region, count(*) AS open_postings FROM core.jobs
WHERE status = 'open' AND in_canada AND in_ontario
UNION ALL
SELECT 'Rest of Canada', count(*) FROM core.jobs
WHERE status = 'open' AND in_canada AND NOT in_ontario AND NOT remote
UNION ALL
SELECT 'Remote for Canada', count(*) FROM core.jobs
WHERE status = 'open' AND in_canada AND NOT in_ontario AND remote
UNION ALL
SELECT 'Outside Canada', count(*) FROM core.jobs
WHERE status = 'open' AND NOT in_canada
UNION ALL
SELECT 'Unknown', count(*) FROM core.jobs
WHERE status = 'open' AND in_canada IS NULL
) AS regions
ORDER BY array_position(
    ARRAY['Ontario', 'Rest of Canada', 'Remote for Canada', 'Outside Canada', 'Unknown'], region
);

-- check: workplaces
SELECT workplace, open_postings FROM (
SELECT 'remote' AS workplace, count(*) AS open_postings FROM core.jobs
WHERE status = 'open' AND workplace_type = 'remote'
UNION ALL
SELECT 'hybrid', count(*) FROM core.jobs
WHERE status = 'open' AND workplace_type = 'hybrid'
UNION ALL
SELECT 'onsite', count(*) FROM core.jobs
WHERE status = 'open' AND workplace_type = 'onsite'
UNION ALL
SELECT 'not stated', count(*) FROM core.jobs
WHERE status = 'open'
  AND (workplace_type IS NULL OR workplace_type NOT IN ('remote', 'hybrid', 'onsite'))
) AS workplaces
ORDER BY array_position(ARRAY['remote', 'hybrid', 'onsite', 'not stated'], workplace);
