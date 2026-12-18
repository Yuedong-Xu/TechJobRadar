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
    -- Role, read from the title; the WHEN order is the priority. Data and ML roles come first,
    -- so "Data Engineering Intern" is Data engineering although it says "engineer"; hardware
    -- comes before design, so "Analog Design" is hardware; full stack before frontend and
    -- backend. Most software titles name no specialty ("Software Engineer Intern"), so they are
    -- "Software (general)": the split follows what titles say, and doesn't guess. Checked
    -- against the 302 intern and co-op titles in Canada on 2026-12-18. A title naming no role
    -- falls back to SimplifyJobs' own category (its department), except "AI/ML/Data": its
    -- titles without a data word were not data roles ("Agile Center of Excellence").
    CASE
        WHEN j.title ~* '(?<!\w)(data engineer\w*|data platform|data infrastructure|etl|big data)(?!\w)'
            THEN 'Data engineering'
        WHEN j.title ~* '(?<!\w)(machine learning|ml|ai|artificial intelligence|deep learning|computer vision|nlp|llm\w*|applied scien\w*|applied research|research scientist|mlops)(?!\w)'
            THEN 'Machine learning & AI'
        WHEN j.title ~* '(?<!\w)(data scien\w*|statistic\w*)(?!\w)'
            THEN 'Data science'
        WHEN j.title ~* '(?<!\w)(quant|quantitative)(?!\w)'
            THEN 'Quant'
        WHEN j.title ~* '(?<!\w)(analyst|analytics|business intelligence|bi|data)(?!\w)'
            THEN 'Data & business analysis'
        WHEN j.title ~* '(?<!\w)(hardware|firmware|embedded|analog|digital design|physical design|logic design|serdes|mixed[- ]signal|ic|vlsi|verification|pcb|semiconductor\w*|automation|automatisation|plc|robot\w*|electrical|electromechanical|electronics?|mechanical|mechatronics|fpga|asic|silicon|chip|circuit|rf|robotics|manufacturing|civil|chemical|process engineer\w*|test engineer\w*|validation|controls)(?!\w)'
            THEN 'Hardware & engineering'
        WHEN j.title ~* '(?<!\w)(it|devops|cloud|infrastructure|site reliability|sre|security|cyber\w*|network\w*|systems administrat\w*|help ?desk|desktop support|technical support|platform)(?!\w)'
            THEN 'IT, cloud & security'
        WHEN j.title ~* '(?<!\w)(full[- ]?stack)(?!\w)' THEN 'Full stack'
        WHEN j.title ~* '(?<!\w)(mobile|ios|android)(?!\w)' THEN 'Mobile'
        WHEN j.title ~* '(?<!\w)(front[- ]?end|ui developer|web developer|web development)(?!\w)'
            THEN 'Frontend'
        WHEN j.title ~* '(?<!\w)(back[- ]?end|api|server|distributed systems)(?!\w)' THEN 'Backend'
        WHEN j.title ~* '(?<!\w)(product manag\w*|product owner|program manag\w*|apm)(?!\w)'
            THEN 'Product management'
        WHEN j.title ~* '(?<!\w)(ux|ui|designer|design)(?!\w)' THEN 'Design'
        WHEN j.title ~* '(?<!\w)(software|developer|development|engineer|engineering|programmer|sde|swe|application)(?!\w)'
            THEN 'Software (general)'
        WHEN c.source = 'simplify' AND j.department = 'Software' THEN 'Software (general)'
        WHEN c.source = 'simplify' AND j.department = 'Quant' THEN 'Quant'
        WHEN c.source = 'simplify' AND j.department = 'Hardware' THEN 'Hardware & engineering'
        WHEN c.source = 'simplify' AND j.department = 'Product' THEN 'Product management'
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
    'One of 15: Software (general), Backend, Frontend, Full stack, Mobile, Data engineering, Data '
    'science, Machine learning & AI, Data & business analysis, Quant, Hardware & engineering, IT, '
    'cloud & security, Product management, Design, Business & other. From the title, else '
    'SimplifyJobs'' category, else Business & other (docs/metrics.md).';
