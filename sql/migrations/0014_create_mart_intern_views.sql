-- The intern market (PLAN.md Step 9, docs/metrics.md): open intern and co-op postings in three
-- areas that nest, the Greater Toronto Area within Ontario within Canada.
--
-- One base view, mart.intern_jobs, turns each posting into one row per area it is in, with
-- CROSS JOIN LATERAL (VALUES ...): a Toronto internship becomes three rows (GTA, Ontario,
-- Canada), an Ottawa one two. Every summary below is then a GROUP BY area, so the three areas
-- come from one query, and an area can't count a posting its larger area misses: the location
-- facts make every GTA posting an Ontario one and every Ontario one a Canadian one.
--
-- Every summary lists all three areas, and its categories, zeros included (the pattern of
-- 0010). A share needs 10 or more postings under it (CLAUDE.md rule 10); so do the pay
-- figures. Counts are always shown.

CREATE VIEW mart.intern_jobs AS
SELECT
    a.area,
    a.area_order,
    o.job_id,
    o.title,
    o.company,
    o.source,
    o.role,
    o.start_term,
    o.duration_months,
    o.skills,
    o.is_new,
    -- Pay per hour in CAD, from the middle of the range: hourly as given, weekly over 40 hours,
    -- monthly times 12 over 2,080 hours, yearly over 2,080 (40 hours for 52 weeks). The hours
    -- are an assumption, stated in docs/metrics.md. Other currencies are left out, not converted.
    CASE WHEN o.pay_currency = 'CAD' THEN
        (o.pay_low + o.pay_high) / 2 * CASE o.pay_period
            WHEN 'hour' THEN 1
            WHEN 'week' THEN 1 / 40.0
            WHEN 'month' THEN 12 / 2080.0
            WHEN 'year' THEN 1 / 2080.0
        END
    END AS hourly_pay_cad
FROM mart.open_jobs AS o
CROSS JOIN LATERAL (
    VALUES ('GTA', 1, o.in_gta), ('Ontario', 2, o.region = 'Ontario'), ('Canada', 3, o.in_canada)
) AS a (area, area_order, is_in)
WHERE o.is_intern_coop AND a.is_in;

COMMENT ON VIEW mart.intern_jobs IS
    'One row per open intern or co-op posting per area it is in (GTA, Ontario, Canada): the '
    'base of every intern summary.';
COMMENT ON COLUMN mart.intern_jobs.area IS 'GTA, Ontario or Canada. A posting has a row for each area it is in.';
COMMENT ON COLUMN mart.intern_jobs.area_order IS 'The order to show the areas in: GTA 1, Ontario 2, Canada 3.';
COMMENT ON COLUMN mart.intern_jobs.job_id IS 'The posting (core.jobs.job_id).';
COMMENT ON COLUMN mart.intern_jobs.title IS 'The posting''s title.';
COMMENT ON COLUMN mart.intern_jobs.company IS 'The employer (mart.open_jobs.company).';
COMMENT ON COLUMN mart.intern_jobs.source IS 'greenhouse, lever, ashby or simplify.';
COMMENT ON COLUMN mart.intern_jobs.role IS 'The role category (mart.open_jobs.role).';
COMMENT ON COLUMN mart.intern_jobs.start_term IS 'When it starts, "Summer 2027"; NULL: not stated.';
COMMENT ON COLUMN mart.intern_jobs.duration_months IS 'How many months it lasts; NULL: not stated.';
COMMENT ON COLUMN mart.intern_jobs.skills IS 'Skills its description names; NULL: no description read.';
COMMENT ON COLUMN mart.intern_jobs.is_new IS 'New this week (mart.open_jobs.is_new).';
COMMENT ON COLUMN mart.intern_jobs.hourly_pay_cad IS
    'Pay per hour in CAD, the middle of the structured range, at 40 hours a week and 2,080 a '
    'year; NULL without a CAD range.';

-- The areas, in order, for the summaries to list every one of them, zeros included.
CREATE VIEW mart.intern_areas AS
SELECT * FROM (VALUES ('GTA', 1), ('Ontario', 2), ('Canada', 3)) AS a (area, area_order);

COMMENT ON VIEW mart.intern_areas IS 'The three areas of the intern summaries, in order.';
COMMENT ON COLUMN mart.intern_areas.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_areas.area_order IS 'The order to show them in.';

-- The headline numbers per area, and how many postings each later breakdown rests on.
CREATE VIEW mart.intern_summary AS
SELECT
    a.area,
    a.area_order,
    count(i.job_id) AS open_postings,
    count(i.job_id) FILTER (WHERE i.is_new) AS new_this_week,
    count(i.start_term) AS with_start_term,
    count(i.duration_months) AS with_duration,
    count(i.hourly_pay_cad) AS with_cad_pay,
    count(i.skills) AS with_description
FROM mart.intern_areas AS a
LEFT JOIN mart.intern_jobs AS i USING (area)
GROUP BY a.area, a.area_order;

COMMENT ON VIEW mart.intern_summary IS 'Open intern and co-op postings per area, and how many state each fact.';
COMMENT ON COLUMN mart.intern_summary.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_summary.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_summary.open_postings IS 'Open intern and co-op postings in the area.';
COMMENT ON COLUMN mart.intern_summary.new_this_week IS 'Of those, new this week.';
COMMENT ON COLUMN mart.intern_summary.with_start_term IS 'Of those, how many state when they start.';
COMMENT ON COLUMN mart.intern_summary.with_duration IS 'Of those, how many state how long they last.';
COMMENT ON COLUMN mart.intern_summary.with_cad_pay IS 'Of those, how many have a CAD pay range.';
COMMENT ON COLUMN mart.intern_summary.with_description IS
    'Of those, how many had a description to read skills from (not SimplifyJobs ones).';

-- Open postings per role, every role listed in every area.
CREATE VIEW mart.intern_by_role AS
WITH roles (role, sort_order) AS (
    VALUES ('Software (general)', 1), ('Backend', 2), ('Frontend', 3), ('Full stack', 4),
           ('Mobile', 5), ('Data engineering', 6), ('Data science', 7),
           ('Machine learning & AI', 8), ('Data & business analysis', 9), ('Quant', 10),
           ('Hardware & engineering', 11), ('IT, cloud & security', 12),
           ('Product management', 13), ('Design', 14), ('Business & other', 15)
),
counts AS (
    SELECT area, role, count(*) AS open_postings FROM mart.intern_jobs GROUP BY area, role
)
SELECT
    a.area,
    a.area_order,
    r.role,
    r.sort_order,
    COALESCE(c.open_postings, 0) AS open_postings,
    CASE WHEN sum(COALESCE(c.open_postings, 0)) OVER (PARTITION BY a.area) >= 10
         THEN COALESCE(c.open_postings, 0) / sum(COALESCE(c.open_postings, 0)) OVER (PARTITION BY a.area)
    END AS share
FROM mart.intern_areas AS a
CROSS JOIN roles AS r
LEFT JOIN counts AS c ON c.area = a.area AND c.role = r.role;

COMMENT ON VIEW mart.intern_by_role IS 'Open intern postings per role, per area, with shares.';
COMMENT ON COLUMN mart.intern_by_role.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_by_role.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_by_role.role IS 'The role category (mart.open_jobs.role).';
COMMENT ON COLUMN mart.intern_by_role.sort_order IS 'The order to show the roles in.';
COMMENT ON COLUMN mart.intern_by_role.open_postings IS 'Open intern postings of this role in the area.';
COMMENT ON COLUMN mart.intern_by_role.share IS
    'open_postings / all open intern postings in the area; NULL under 10 postings.';

-- Open postings per start term, in calendar order, then "Not stated".
CREATE VIEW mart.intern_by_term AS
WITH counts AS (
    SELECT area, COALESCE(start_term, 'Not stated') AS term, count(*) AS open_postings
    FROM mart.intern_jobs
    GROUP BY area, COALESCE(start_term, 'Not stated')
)
SELECT
    c.area,
    a.area_order,
    c.term,
    -- "Summer 2027" sorts as 2027 then Winter, Spring, Summer, Fall; "Not stated" goes last.
    CASE WHEN c.term = 'Not stated' THEN 99999
         ELSE split_part(c.term, ' ', 2)::int * 10
              + array_position(ARRAY['Winter', 'Spring', 'Summer', 'Fall'], split_part(c.term, ' ', 1))
    END AS sort_order,
    c.open_postings,
    CASE WHEN sum(c.open_postings) OVER (PARTITION BY c.area) >= 10
         THEN c.open_postings / sum(c.open_postings) OVER (PARTITION BY c.area)
    END AS share
FROM counts AS c
JOIN mart.intern_areas AS a USING (area);

COMMENT ON VIEW mart.intern_by_term IS
    'Open intern postings per start term, per area: terms that occur, and "Not stated".';
COMMENT ON COLUMN mart.intern_by_term.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_by_term.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_by_term.term IS '"Summer 2027", or "Not stated".';
COMMENT ON COLUMN mart.intern_by_term.sort_order IS 'Calendar order (year, then Winter to Fall); Not stated last.';
COMMENT ON COLUMN mart.intern_by_term.open_postings IS 'Open intern postings starting that term.';
COMMENT ON COLUMN mart.intern_by_term.share IS
    'open_postings / all open intern postings in the area, Not stated included; NULL under 10.';

-- Open postings per length: 4, 8, 12, 16 months and "Not stated", all listed.
CREATE VIEW mart.intern_by_duration AS
WITH lengths (duration, months, sort_order) AS (
    VALUES ('4 months', 4, 1), ('8 months', 8, 2), ('12 months', 12, 3), ('16 months', 16, 4),
           ('Not stated', NULL, 5)
),
counts AS (
    SELECT area, duration_months, count(*) AS open_postings
    FROM mart.intern_jobs
    GROUP BY area, duration_months
)
SELECT
    a.area,
    a.area_order,
    l.duration,
    l.sort_order,
    COALESCE(c.open_postings, 0) AS open_postings,
    CASE WHEN sum(COALESCE(c.open_postings, 0)) OVER (PARTITION BY a.area) >= 10
         THEN COALESCE(c.open_postings, 0) / sum(COALESCE(c.open_postings, 0)) OVER (PARTITION BY a.area)
    END AS share
FROM mart.intern_areas AS a
CROSS JOIN lengths AS l
-- IS NOT DISTINCT FROM is = that treats NULL as equal to NULL: "Not stated" meets the NULLs.
LEFT JOIN counts AS c ON c.area = a.area AND c.duration_months IS NOT DISTINCT FROM l.months;

COMMENT ON VIEW mart.intern_by_duration IS 'Open intern postings per length, per area, with shares.';
COMMENT ON COLUMN mart.intern_by_duration.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_by_duration.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_by_duration.duration IS '4, 8, 12 or 16 months, or Not stated.';
COMMENT ON COLUMN mart.intern_by_duration.sort_order IS 'The order to show the lengths in.';
COMMENT ON COLUMN mart.intern_by_duration.open_postings IS 'Open intern postings of that length.';
COMMENT ON COLUMN mart.intern_by_duration.share IS
    'open_postings / all open intern postings in the area, Not stated included; NULL under 10.';

-- Open intern postings per employer, per area. The API keeps the top 15.
CREATE VIEW mart.intern_employers AS
SELECT area, area_order, company, count(*) AS open_postings
FROM mart.intern_jobs
GROUP BY area, area_order, company;

COMMENT ON VIEW mart.intern_employers IS 'Open intern postings per employer, per area.';
COMMENT ON COLUMN mart.intern_employers.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_employers.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_employers.company IS 'The employer (mart.open_jobs.company).';
COMMENT ON COLUMN mart.intern_employers.open_postings IS 'Its open intern postings in the area.';

-- Pay per hour in CAD, per area: the median and the middle half, from 10 postings up.
CREATE VIEW mart.intern_pay AS
WITH pay AS (
    SELECT
        area,
        count(hourly_pay_cad) AS postings,
        percentile_cont(0.25) WITHIN GROUP (ORDER BY hourly_pay_cad) AS p25,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY hourly_pay_cad) AS median,
        percentile_cont(0.75) WITHIN GROUP (ORDER BY hourly_pay_cad) AS p75
    FROM mart.intern_jobs
    WHERE hourly_pay_cad IS NOT NULL
    GROUP BY area
)
SELECT
    a.area,
    a.area_order,
    COALESCE(p.postings, 0) AS postings,
    CASE WHEN p.postings >= 10 THEN round(p.median::numeric, 2) END AS median_hourly_cad,
    CASE WHEN p.postings >= 10 THEN round(p.p25::numeric, 2) END AS p25_hourly_cad,
    CASE WHEN p.postings >= 10 THEN round(p.p75::numeric, 2) END AS p75_hourly_cad
FROM mart.intern_areas AS a
LEFT JOIN pay AS p USING (area);

COMMENT ON VIEW mart.intern_pay IS
    'Intern pay per hour in CAD, per area: the median and quartiles of the postings with a CAD '
    'range; NULL under 10 such postings (CLAUDE.md rule 10).';
COMMENT ON COLUMN mart.intern_pay.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_pay.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_pay.postings IS 'Open intern postings in the area with a CAD pay range.';
COMMENT ON COLUMN mart.intern_pay.median_hourly_cad IS 'The median of their hourly pay; NULL under 10 postings.';
COMMENT ON COLUMN mart.intern_pay.p25_hourly_cad IS 'A quarter earn less than this; NULL under 10 postings.';
COMMENT ON COLUMN mart.intern_pay.p75_hourly_cad IS 'A quarter earn more than this; NULL under 10 postings.';

-- How often each skill is asked for, per area. unnest() turns each posting's skills array into
-- one row per skill. The share's denominator is the postings with a description, not all of
-- them: a SimplifyJobs posting (no description) says nothing about skills either way.
CREATE VIEW mart.intern_skills AS
WITH described AS (
    SELECT area, count(*) AS postings FROM mart.intern_jobs WHERE skills IS NOT NULL GROUP BY area
),
asked AS (
    SELECT i.area, s.skill, count(*) AS postings
    FROM mart.intern_jobs AS i
    CROSS JOIN LATERAL unnest(i.skills) AS s (skill)
    GROUP BY i.area, s.skill
)
SELECT
    k.area,
    a.area_order,
    k.skill,
    k.postings,
    d.postings AS described_postings,
    CASE WHEN d.postings >= 10 THEN k.postings::numeric / d.postings END AS share
FROM asked AS k
JOIN described AS d USING (area)
JOIN mart.intern_areas AS a USING (area);

COMMENT ON VIEW mart.intern_skills IS
    'Per area, each skill asked for by at least one open intern posting with a description.';
COMMENT ON COLUMN mart.intern_skills.area IS 'GTA, Ontario or Canada.';
COMMENT ON COLUMN mart.intern_skills.area_order IS 'The order to show the areas in.';
COMMENT ON COLUMN mart.intern_skills.skill IS 'A skill from the dictionary (techjobradar/normalize/skills.py).';
COMMENT ON COLUMN mart.intern_skills.postings IS 'Open intern postings in the area whose description names it.';
COMMENT ON COLUMN mart.intern_skills.described_postings IS
    'Open intern postings in the area with a description: the share''s denominator.';
COMMENT ON COLUMN mart.intern_skills.share IS
    'postings / described_postings; NULL when fewer than 10 postings had a description.';
