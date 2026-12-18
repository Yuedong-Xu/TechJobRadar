-- Facts for the intern market analysis (PLAN.md Step 9), judged at load from the raw job, which
-- isn't stored. Like the location columns of 0003, they fill themselves: every load overwrites
-- the postings it sees, so within an hour of deploying, every open posting has them. NULL means
-- the posting hasn't been loaded since this migration.

ALTER TABLE core.jobs
    ADD COLUMN in_gta boolean,  -- names a place in the Greater Toronto Area
    ADD COLUMN start_term text,  -- when an internship starts: "Summer 2027"
    ADD COLUMN duration_months smallint  -- how long it lasts: 4, 8, 12 or 16
        CHECK (duration_months IN (4, 8, 12, 16));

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
