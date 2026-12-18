-- A SimplifyJobs list's board now holds its postings on every job-board system we know but
-- don't fetch directly (Workday, SmartRecruiters, iCIMS, Oracle and others; PLAN.md, "Other
-- systems through SimplifyJobs"), not only its Workday postings. The one description that
-- said "Workday postings" changes with it (docs/data-dictionary.md). Comments only: no table,
-- view or data changes.

COMMENT ON COLUMN core.companies.source IS
    'The ATS: greenhouse, lever, ashby or workable; or simplify, a SimplifyJobs list holding '
    'many employers'' postings on systems not fetched directly (Workday, SmartRecruiters, '
    'iCIMS and others).';
