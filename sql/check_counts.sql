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

-- The intern market (Step 9). An internship is an open posting whose title names one, the
-- phrases of mart.open_jobs.is_intern_coop; the areas are written as three WHERE clauses,
-- not the views' LATERAL rows.

-- check: intern_summary
SELECT area, open_postings FROM (
    SELECT 'GTA' AS area, 1 AS area_order, count(*) AS open_postings FROM core.jobs
    WHERE status = 'open' AND in_gta
      AND title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
    UNION ALL
    SELECT 'Ontario', 2, count(*) FROM core.jobs
    WHERE status = 'open' AND in_canada AND in_ontario
      AND title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
    UNION ALL
    SELECT 'Canada', 3, count(*) FROM core.jobs
    WHERE status = 'open' AND in_canada
      AND title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
) AS areas
ORDER BY area_order;

-- check: intern_employers_gta
SELECT COALESCE(j.company_name, c.name) AS company, count(*) AS open_postings
FROM core.jobs AS j
JOIN core.companies AS c USING (company_id)
WHERE j.status = 'open' AND j.in_gta
  AND j.title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
GROUP BY 1
ORDER BY open_postings DESC, company
LIMIT 15;

-- check: intern_pay_ontario
-- The hourly CAD figure of each paid internship in Ontario, from the range's middle; the median
-- of these is the Market's Ontario median when there are 10 or more.
SELECT count(*) AS postings,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY hourly)::numeric, 2) AS median
FROM (
    SELECT (pay_low + pay_high) / 2 / CASE pay_period
               WHEN 'hour' THEN 1 WHEN 'week' THEN 40 WHEN 'month' THEN 2080 / 12.0
               WHEN 'year' THEN 2080 END AS hourly
    FROM core.jobs
    WHERE status = 'open' AND in_canada AND in_ontario AND pay_currency = 'CAD'
      AND title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
) AS paid;

-- check: intern_skills_gta
SELECT skill, count(*) AS postings
FROM core.jobs, unnest(skills) AS skill
WHERE status = 'open' AND in_gta
  AND title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
GROUP BY skill
ORDER BY postings DESC, skill
LIMIT 15;
