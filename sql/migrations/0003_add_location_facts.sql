-- Where each posting is (PLAN.md §3, §4): three facts the loader judges from every location
-- field of the raw job (techjobradar/normalize/location.py). They can't be worked out from
-- core.jobs.location later: that text leaves out fields such as Greenhouse's offices and
-- Ashby's addresses, and the raw job isn't stored. Alerts filter on them (Step 5).
--
-- NULL means the posting hasn't been loaded since this migration. The next successful load
-- of its board fills them, because every load overwrites the postings it sees.
ALTER TABLE core.jobs
    ADD COLUMN in_canada  boolean,  -- in Canada, or remote and open to people in Canada
    ADD COLUMN in_ontario boolean,  -- names a place in Ontario
    ADD COLUMN remote     boolean;  -- remote, by the ATS's workplace type, else the location text
