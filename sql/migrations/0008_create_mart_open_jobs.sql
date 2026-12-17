-- The dashboard's layer (Step 8, PLAN.md §3 and §4.1). The mart schema holds views only: they
-- store nothing and are computed from core.* each time they are read, so they can never be out
-- of date and need no loader. The API reads mart.* and never core.* directly, so the tables can
-- change without breaking it, as long as the views are updated with them.
CREATE SCHEMA IF NOT EXISTS mart;

COMMENT ON SCHEMA mart IS
    'Views for the dashboard (Step 8): computed from core.* when read; the API reads only these.';

-- One row per open posting, with the fields the dashboard shows and the categories it counts.
--
-- region sorts every posting into exactly one of five buckets, so the buckets add up to all
-- open postings and none is dropped or counted twice (CLAUDE.md rule 8). The CASE branches are
-- tried in order, so their order is the priority:
--   1. Unknown:           the location facts are NULL (not loaded since migration 0003);
--   2. Outside Canada:    not in Canada. A posting whose text names an Ontario place but isn't
--                         in Canada (Staten Island's "Richmond Hill Rd") lands here;
--   3. Ontario:           in Canada and names an Ontario place, remote or not;
--   4. Remote for Canada: in Canada, remote, and names no Ontario place;
--   5. Rest of Canada:    everything left: in Canada, not remote, outside Ontario.
CREATE VIEW mart.open_jobs AS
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
    ) AS for_me
FROM (
    -- The window function runs over every posting of the board, closed ones included, before
    -- the WHERE below keeps only open ones: a board's first load can have closed since.
    -- Unlike GROUP BY, a window function keeps every row and adds the group's value to each.
    SELECT jobs.*, min(jobs.first_seen_at) OVER (PARTITION BY jobs.company_id) AS board_first_seen
    FROM core.jobs AS jobs
) AS j
JOIN core.companies AS c USING (company_id)
WHERE j.status = 'open';

COMMENT ON VIEW mart.open_jobs IS
    'One row per open posting (core.jobs status open), with its employer and the categories '
    'the dashboard filters and counts by.';
COMMENT ON COLUMN mart.open_jobs.job_id IS 'The posting (core.jobs.job_id).';
COMMENT ON COLUMN mart.open_jobs.title IS 'The posting''s title, as its ATS writes it.';
COMMENT ON COLUMN mart.open_jobs.company IS
    'The employer: core.jobs.company_name on boards that hold many employers (simplify), '
    'else the board''s company name.';
COMMENT ON COLUMN mart.open_jobs.location IS
    'Every location the posting names, joined with "; ". May be NULL.';
COMMENT ON COLUMN mart.open_jobs.url IS
    'The original posting. The dashboard links here instead of showing the description '
    '(CLAUDE.md rule 6).';
COMMENT ON COLUMN mart.open_jobs.source IS 'Where it came from: greenhouse, lever, ashby or simplify.';
COMMENT ON COLUMN mart.open_jobs.posted_at IS 'The ATS''s own date (Ashby: when last published).';
COMMENT ON COLUMN mart.open_jobs.first_seen_at IS 'Fetch time of the first run that saw it.';
COMMENT ON COLUMN mart.open_jobs.in_canada IS
    'In Canada, or remote and open to people in Canada (core.jobs.in_canada).';
COMMENT ON COLUMN mart.open_jobs.in_ontario IS
    'Names a place in Ontario (core.jobs.in_ontario). Can be true outside Canada, such as an '
    'American street named after an Ontario town; region handles that.';
COMMENT ON COLUMN mart.open_jobs.remote IS
    'Remote, by the ATS''s workplace type, else the location text (core.jobs.remote).';
COMMENT ON COLUMN mart.open_jobs.workplace IS
    'remote, hybrid or onsite as the ATS states it; "not stated" when it says nothing (all of '
    'Greenhouse and simplify) or something else (Lever''s "unspecified").';
COMMENT ON COLUMN mart.open_jobs.region IS
    'Exactly one of: Ontario, Rest of Canada, Remote for Canada, Outside Canada, Unknown (no '
    'location facts yet). The five add up to all open postings.';
COMMENT ON COLUMN mart.open_jobs.is_intern_coop IS
    'The title names an internship or co-op as a whole word: intern(s), internship(s), co-op, '
    'coop, co op, student, stagiaire (French). Any case.';
COMMENT ON COLUMN mart.open_jobs.is_new_grad IS
    'The title names an entry-level role as a whole word: new grad(s), college or university '
    'grad, graduate(s), entry level, early career, early talent, junior, jr. Any case. A '
    'posting can be both this and is_intern_coop.';
COMMENT ON COLUMN mart.open_jobs.is_new IS
    'New this week: first seen in the last 7 days, later than its board''s first load (the '
    'board''s earliest first_seen_at), so a newly added board''s backlog doesn''t count.';
COMMENT ON COLUMN mart.open_jobs.for_me IS
    'Matches my alert rules: it has a telegram row in ops.alerts_sent. A posting alerted under '
    'earlier, wider rules still counts.';
