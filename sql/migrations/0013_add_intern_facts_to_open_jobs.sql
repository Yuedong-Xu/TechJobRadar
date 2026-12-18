-- The intern market analysis's facts on every open posting (PLAN.md Step 9): the columns of
-- migration 0012, and a role category read from the title. mart.open_jobs keeps its 0008
-- columns and order; the new ones come after them.

CREATE OR REPLACE VIEW mart.open_jobs AS
SELECT
    j.job_id,
    j.title,
    COALESCE(j.company_name, c.name) AS company,
    j.location,
    j.url,
    c.source,
    j.posted_at,
    j.first_seen_at,
    j.in_canada,
    j.in_ontario,
    j.remote,
    CASE
        WHEN j.workplace_type IN ('remote', 'hybrid', 'onsite') THEN j.workplace_type
        ELSE 'not stated'
    END AS workplace,
    CASE
        WHEN j.in_canada IS NULL THEN 'Unknown'
        WHEN NOT j.in_canada THEN 'Outside Canada'
        WHEN j.in_ontario THEN 'Ontario'
        WHEN j.remote THEN 'Remote for Canada'
        ELSE 'Rest of Canada'
    END AS region,
    -- Level, read from the title. ~* is a case-insensitive regular expression. (?<!\w) and
    -- (?!\w) say "no letter or digit right before / after", so each phrase matches only as a
    -- whole word, the rule alerts use (techjobradar/alerts/rules.py): "intern" finds "Data
    -- Intern" but not "Internal Tools" or "International", and "graduate" doesn't find
    -- "Undergraduate". The phrases were checked against the open titles on 2026-12-17:
    -- "stage", "placement", "campus" and "apprentice" were left out, being mostly other things
    -- ("Stage Crew Chief", "Placement Specialist", "Campus Security", UK apprenticeships).
    j.title ~* '(?<!\w)(?:intern|interns|internship|internships|co-op|coop|co op|student|stagiaire)(?!\w)'
        AS is_intern_coop,
    j.title ~* '(?<!\w)(?:new grad|new grads|college grad|college grads|university grad|graduate|graduates|entry level|entry-level|early career|early talent|junior|jr)(?!\w)'
        AS is_new_grad,
    -- New this week: first seen in the last 7 days, and not part of its board's first load.
    -- A board's first load brings every posting it has, old or new, so on the day a board is
    -- added (or the database starts, as RDS did on 2026-12-04) all its postings would look new
    -- for a week. board_first_seen, the earliest first_seen_at of the board, marks that load.
    j.first_seen_at > j.board_first_seen
        AND j.first_seen_at >= now() - interval '7 days' AS is_new,
    -- Matches my alert rules: an alert was queued for it (ops.alerts_sent). The rules live only
    -- in config/alerts.yaml and are applied once, by the alerts; reading their record here
    -- means the dashboard always agrees with what reached my phone. EXISTS is a semi-join:
    -- keep the posting if at least one matching row exists (alerts/notify.py uses the
    -- opposite, NOT EXISTS, an anti-join, to find postings not alerted yet).
    EXISTS (
        SELECT 1 FROM ops.alerts_sent AS a
        WHERE a.job_id = j.job_id AND a.channel = 'telegram'
    ) AS for_me,
    -- Added in 0013 for the intern market analysis (PLAN.md Step 9). CREATE OR REPLACE VIEW can
    -- only add columns after the existing ones, so everything above is unchanged from 0008.
    j.in_gta,
    j.start_term,
    j.duration_months,
    j.pay_low,
    j.pay_high,
    j.pay_currency,
    j.pay_period,
    j.skills,
    -- Role, read from the title; the WHEN order is the priority, so "Data Engineering Intern"
    -- is Data & ML although it says "engineer", and "Analog Design" is hardware although it
    -- says "design". Checked against the 302 intern and co-op titles in Canada on 2026-12-18.
    -- A title that names no role falls back to SimplifyJobs' own category (its department),
    -- then to "Business & other".
    CASE
        WHEN j.title ~* '(?<!\w)(machine learning|ml|ai|artificial intelligence|deep learning|data scien\w*|data engineer\w*|computer vision|nlp|llm\w*|research scientist|applied scien\w*|applied research|quant|quantitative)(?!\w)'
            THEN 'Data & ML'
        WHEN j.title ~* '(?<!\w)(analyst|analytics|business intelligence|bi|data)(?!\w)'
            THEN 'Data & business analysis'
        WHEN j.title ~* '(?<!\w)(hardware|firmware|embedded|analog|digital design|physical design|logic design|serdes|mixed[- ]signal|ic|vlsi|verification|pcb|semiconductor\w*|automation|automatisation|plc|robot\w*|electrical|electromechanical|electronics?|mechanical|mechatronics|fpga|asic|silicon|chip|circuit|rf|robotics|manufacturing|civil|chemical|process engineer\w*|test engineer\w*|validation|controls)(?!\w)'
            THEN 'Hardware & engineering'
        WHEN j.title ~* '(?<!\w)(it|devops|cloud|infrastructure|site reliability|sre|security|cyber\w*|network\w*|systems administrat\w*|help ?desk|desktop support|technical support|platform)(?!\w)'
            THEN 'IT, cloud & security'
        WHEN j.title ~* '(?<!\w)(product manag\w*|product owner|program manag\w*|product design\w*|ux|ui|designer|design)(?!\w)'
            THEN 'Product & design'
        WHEN j.title ~* '(?<!\w)(software|developer|development|engineer|engineering|programmer|sde|swe|backend|back-end|frontend|front-end|full[- ]?stack|mobile|ios|android|web|application)(?!\w)'
            THEN 'Software engineering'
        WHEN c.source = 'simplify' AND j.department = 'Software' THEN 'Software engineering'
        WHEN c.source = 'simplify' AND j.department IN ('AI/ML/Data', 'Quant') THEN 'Data & ML'
        WHEN c.source = 'simplify' AND j.department = 'Hardware' THEN 'Hardware & engineering'
        WHEN c.source = 'simplify' AND j.department = 'Product' THEN 'Product & design'
        ELSE 'Business & other'
    END AS role
FROM (
    -- The window function runs over every posting of the board, closed ones included, before
    -- the WHERE below keeps only open ones: a board's first load can have closed since.
    -- Unlike GROUP BY, a window function keeps every row and adds the group's value to each.
    SELECT jobs.*, min(jobs.first_seen_at) OVER (PARTITION BY jobs.company_id) AS board_first_seen
    FROM core.jobs AS jobs
) AS j
JOIN core.companies AS c USING (company_id)
WHERE j.status = 'open';

COMMENT ON COLUMN mart.open_jobs.in_gta IS
    'Names a place in the Greater Toronto Area (core.jobs.in_gta); such a posting is also in '
    'Ontario and Canada.';
COMMENT ON COLUMN mart.open_jobs.start_term IS 'When an internship starts: "Summer 2027" (core.jobs.start_term).';
COMMENT ON COLUMN mart.open_jobs.duration_months IS 'How many months an internship lasts (core.jobs.duration_months).';
COMMENT ON COLUMN mart.open_jobs.pay_low IS 'The lowest pay of the structured range (core.jobs.pay_low).';
COMMENT ON COLUMN mart.open_jobs.pay_high IS 'The highest pay of the structured range (core.jobs.pay_high).';
COMMENT ON COLUMN mart.open_jobs.pay_currency IS 'The pay range''s currency (core.jobs.pay_currency).';
COMMENT ON COLUMN mart.open_jobs.pay_period IS 'What the pay range is per: hour, week, month, year.';
COMMENT ON COLUMN mart.open_jobs.skills IS
    'Skills the internship''s description names; NULL when there was none to read (core.jobs.skills).';
COMMENT ON COLUMN mart.open_jobs.role IS
    'One of: Software engineering, Data & ML, Data & business analysis, Hardware & engineering, '
    'IT, cloud & security, Product & design, Business & other. From the title, else SimplifyJobs'' '
    'category, else Business & other (docs/metrics.md).';
