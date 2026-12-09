-- The employer of each posting, for boards that hold many employers (Step 7, PLAN.md
-- "Workday through SimplifyJobs"). A simplify board is one SimplifyJobs list, so its
-- core.companies row names the list ("SimplifyJobs internships"), not the employer.
--
-- NULL for every other source: there the board is the employer, and core.companies.name is
-- its name. Read the employer as COALESCE(j.company_name, c.name).
--
-- Adding a nullable column with no default only changes the catalog: PostgreSQL doesn't
-- rewrite the table, so this is instant even with tens of thousands of rows.
ALTER TABLE core.jobs ADD COLUMN company_name text;

COMMENT ON COLUMN core.jobs.company_name IS
    'The employer, when the board holds many (source simplify); NULL when the board is the '
    'employer. Show COALESCE(company_name, core.companies.name).';
