-- Facts for the intern market analysis (PLAN.md Step 9), judged at load from the raw job, which
-- isn't stored. Like the location columns of 0003, they fill themselves: every load overwrites
-- the postings it sees, so within an hour of deploying, every open posting has them. NULL means
-- the posting hasn't been loaded since this migration.

ALTER TABLE core.jobs
    ADD COLUMN in_gta boolean,  -- names a place in the Greater Toronto Area
    ADD COLUMN start_term text,  -- when an internship starts: "Summer 2027"
    ADD COLUMN duration_months smallint  -- how long it lasts: 4, 8, 12 or 16
        CHECK (duration_months IN (4, 8, 12, 16)),
    ADD COLUMN pay_low numeric(12, 2),  -- the pay range, in whole units of pay_currency
    ADD COLUMN pay_high numeric(12, 2),
    ADD COLUMN pay_currency text,  -- ISO 4217: CAD, USD
    ADD COLUMN pay_period text  -- what the range is per
        CHECK (pay_period IN ('hour', 'week', 'month', 'year')),
    ADD COLUMN skills text[],  -- the skills an internship's description names
    -- All four or none: a range means nothing without its currency and period.
    ADD CONSTRAINT jobs_pay_complete CHECK (
        (pay_low IS NULL) = (pay_high IS NULL)
        AND (pay_low IS NULL) = (pay_currency IS NULL)
        AND (pay_low IS NULL) = (pay_period IS NULL)
    );

COMMENT ON COLUMN core.jobs.in_gta IS
    'Names a place in the Greater Toronto Area: Toronto and the regions of Durham, York, Peel '
    'and Halton (techjobradar/normalize/location.py). A GTA posting is also in_ontario and '
    'in_canada. NULL: not loaded since migration 0012.';
COMMENT ON COLUMN core.jobs.start_term IS
    'When an internship starts, as "Season YYYY" (Winter, Spring, Summer, Fall): from '
    'SimplifyJobs'' terms, else the title, else the description; a start month maps to its '
    'co-op term (January to April is Winter). Read for every posting; it means something for '
    'internships (techjobradar/normalize/internship.py). NULL: not stated, or not loaded since '
    'migration 0012.';
COMMENT ON COLUMN core.jobs.duration_months IS
    'How many months an internship lasts (4, 8, 12 or 16), from the title, else from the '
    'description where the length comes with words such as "co-op term" or "Duration:"; a range '
    'counts as its first number. NULL: not stated, or not loaded since migration 0012.';
COMMENT ON COLUMN core.jobs.pay_low IS
    'The lowest pay of the posting''s structured pay range, in whole units of pay_currency per '
    'pay_period (techjobradar/normalize/pay.py). NULL: the ATS states no range that fits its '
    'period, or not loaded since migration 0012. Pay written only in the description is not read.';
COMMENT ON COLUMN core.jobs.pay_high IS 'The highest pay of the range; equal to pay_low for one figure.';
COMMENT ON COLUMN core.jobs.pay_currency IS 'The range''s currency, ISO 4217 (CAD, USD, EUR...).';
COMMENT ON COLUMN core.jobs.pay_period IS
    'What the range is per: hour, week, month or year. Greenhouse states none: its range title '
    'decides ("Hourly Pay Range"), else the size (under 500 hourly, from 10,000 yearly).';
COMMENT ON COLUMN core.jobs.skills IS
    'The skills an internship''s description names, from a fixed dictionary, in its order '
    '(techjobradar/normalize/skills.py). An empty array: it has a description that names none. '
    'NULL: there was no description to read (SimplifyJobs lists, postings that are not '
    'internships), or not loaded since migration 0012. Share of a skill = postings naming it / '
    'postings whose skills are not NULL.';
