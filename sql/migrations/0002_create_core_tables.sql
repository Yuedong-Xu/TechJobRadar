-- Current state of every tracked job board and posting (PLAN.md §3). There is no history:
-- each load overwrites a posting's fields with the latest values, and a posting that
-- disappears is marked closed. The raw responses in data/raw/ are the only history.
CREATE SCHEMA IF NOT EXISTS core;

-- One row per job board.
CREATE TABLE core.companies (
    company_id  bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source      text        NOT NULL,  -- the ATS: greenhouse, lever or ashby
    board_token text        NOT NULL,  -- the board's name on its ATS, as last written
    name        text        NOT NULL,  -- the company name from the watchlist
    last_run_id text,                  -- newest run loaded for this board; a file from that
                                       -- run or an older one is skipped
    empty_since timestamptz            -- when the board first came back empty while it had
                                       -- 5 or more open postings; cleared when postings return
);

-- Tokens are case-insensitive (Ashby links write "Crusoe" and "crusoe"), so the key is too.
CREATE UNIQUE INDEX companies_board_key ON core.companies (source, lower(board_token));

-- One row per posting, holding its latest fields.
CREATE TABLE core.jobs (
    job_id          bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id      bigint      NOT NULL REFERENCES core.companies (company_id),
    source_job_id   text        NOT NULL,  -- the posting's id on its ATS
    title           text        NOT NULL,
    location        text,                  -- every location the posting names, joined with "; "
    department      text,
    employment_type text,                  -- as the ATS writes it ("FullTime", "Intern", ...);
                                           -- Greenhouse has no such field
    workplace_type  text,                  -- remote, hybrid or onsite, when the ATS says
    url             text,                  -- the posting's page on the company's job board
    posted_at       timestamptz,           -- the ATS's own date (Ashby: when last published)
    status          text        NOT NULL CHECK (status IN ('open', 'closed')),
    first_seen_at   timestamptz NOT NULL,  -- fetch time of the first run that saw it
    last_seen_at    timestamptz NOT NULL,  -- fetch time of the latest run that saw it
    closed_at       timestamptz,           -- fetch time of the run that closed it
    missed_runs     smallint    NOT NULL DEFAULT 0 CHECK (missed_runs >= 0),
                                           -- runs in a row without it; it closes at 2
    UNIQUE (company_id, source_job_id),
    CHECK ((status = 'closed') = (closed_at IS NOT NULL))
);
