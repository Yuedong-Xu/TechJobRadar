-- Facts for the intern market analysis (PLAN.md Step 9), judged at load from the raw job, which
-- isn't stored. Like the location columns of 0003, they fill themselves: every load overwrites
-- the postings it sees, so within an hour of deploying, every open posting has them. NULL means
-- the posting hasn't been loaded since this migration.

ALTER TABLE core.jobs
    ADD COLUMN in_gta boolean;  -- names a place in the Greater Toronto Area

COMMENT ON COLUMN core.jobs.in_gta IS
    'Names a place in the Greater Toronto Area: Toronto and the regions of Durham, York, Peel '
    'and Halton (techjobradar/normalize/location.py). A GTA posting is also in_ontario and '
    'in_canada. NULL: not loaded since migration 0012.';
