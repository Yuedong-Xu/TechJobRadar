-- Step 10 adds Workable (source 'workable'). The descriptions that list the sources, or say
-- how each ATS states a field, now name it too (docs/data-dictionary.md). Comments only: no
-- table, view or data changes. core.companies.source and the core.jobs columns below were
-- described only by comments in migration 0002; COMMENT ON puts the description in the
-- database itself, where \d+ and other tools show it.

COMMENT ON COLUMN core.companies.source IS
    'The ATS: greenhouse, lever, ashby or workable; or simplify, a SimplifyJobs list holding '
    'many employers'' Workday postings.';
COMMENT ON COLUMN core.jobs.source_job_id IS
    'The posting''s id on its ATS (Workable: the shortcode).';
COMMENT ON COLUMN core.jobs.workplace_type IS
    'remote, hybrid or onsite, when the ATS says. Workable says only whether a job is remote, '
    'so its postings are remote or NULL.';
COMMENT ON COLUMN core.jobs.posted_at IS
    'The ATS''s own date (Ashby: when last published). Workable gives a day only, stored as '
    'midnight UTC: show it as a UTC date.';

COMMENT ON COLUMN mart.open_jobs.source IS
    'Where it came from: greenhouse, lever, ashby, workable or simplify.';
COMMENT ON COLUMN mart.open_jobs.posted_at IS
    'The ATS''s own date (Ashby: when last published; Workable: a day, as midnight UTC).';
COMMENT ON COLUMN mart.open_jobs.workplace IS
    'remote, hybrid or onsite as the ATS states it; "not stated" when it says nothing (all of '
    'Greenhouse and simplify, and Workable''s jobs that aren''t remote: it doesn''t tell on-site '
    'from hybrid) or something else (Lever''s "unspecified").';
COMMENT ON COLUMN mart.board_health.source IS 'greenhouse, lever, ashby, workable or simplify.';
COMMENT ON COLUMN mart.intern_jobs.source IS 'greenhouse, lever, ashby, workable or simplify.';
