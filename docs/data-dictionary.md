# Data dictionary

Every table and column in the database, as created by `sql/migrations/` (the source of truth;
each column is described there too). The same schema runs locally (Docker PostgreSQL 16) and
on AWS (RDS PostgreSQL 16, applied by the migrate Lambda).

**Current state only.** The database keeps each posting's latest fields; there is no history
of changes (PLAN.md §2 decision 3). A load overwrites what it sees and marks what's missing.
The raw API responses are the only history: `data/raw/` on the laptop, and `raw/<run_id>.tar`
in S3 on AWS, kept 7 days.

Times are `timestamptz` and refer to the **fetch time** of a run, not the load time, so
reloading an old run gives the same values.

## Schemas

| Schema | Holds |
|---|---|
| `core` | Job boards and postings: the current state |
| `ops` | What the pipeline did: alerts sent |
| `mart` | Views for the dashboard (Step 8): computed from `core` when read; the API reads only these |
| `public` | `schema_migrations`, the migrations applied (`techjobradar/db/migrate.py`) |

## core.companies

One row per tracked job board. A company with boards on two ATSs has two rows.

| Column | Type | Null | Meaning |
|---|---|---|---|
| `company_id` | bigint, identity | no | Primary key |
| `source` | text | no | The ATS: `greenhouse`, `lever`, `ashby` or `workable` (Step 10); or `simplify`, a SimplifyJobs list holding many employers' postings on systems not fetched directly (Workday; since 2026-12-18 also SmartRecruiters, iCIMS and others, migration 0016) |
| `board_token` | text | no | The board's name on its ATS, as last written in the watchlist (for `simplify`, the repo name, such as `Summer2027-Internships`) |
| `name` | text | no | The company name from the watchlist |
| `last_run_id` | text | yes | The newest run loaded for this board. A file from that run or an older one is skipped, so loading is idempotent and never goes back in time |
| `empty_since` | timestamptz | yes | When the board first came back empty while it had 5 or more open postings (a *suspicious empty*); cleared when postings return |
| `last_status` | text | yes | The latest fetch's status, as its raw file states it: `success`, `empty`, `failed` or `not_found`. NULL: not loaded since migration 0007 |
| `last_fetched_at` | timestamptz | yes | Fetch time of the latest run loaded for the board, failed fetches included (migration 0007) |

Unique: `(source, lower(board_token))`. Tokens are case-insensitive (Ashby links write both
`Crusoe` and `crusoe`).

## core.jobs

One row per posting, holding its latest fields.

| Column | Type | Null | Meaning |
|---|---|---|---|
| `job_id` | bigint, identity | no | Primary key |
| `company_id` | bigint | no | The board (`core.companies`) |
| `source_job_id` | text | no | The posting's id on its ATS (Workable: the `shortcode`) |
| `title` | text | no | |
| `location` | text | yes | Every location the posting names, joined with `"; "` |
| `department` | text | yes | For `simplify`, SimplifyJobs' job category (`Software`, `AI/ML/Data`, `Hardware`, …) |
| `employment_type` | text | yes | As the ATS writes it (`FullTime`, `Intern`, `Full-time`, …). Greenhouse has no such field |
| `workplace_type` | text | yes | `remote`, `hybrid` or `onsite`, when the ATS says. Workable says only whether a job is remote, so its postings are `remote` or NULL |
| `url` | text | yes | The posting's page on the company's board. The app links here instead of showing the description (CLAUDE.md rule 6) |
| `posted_at` | timestamptz | yes | The ATS's own date (Ashby: when last published). Workable gives a day only, stored as midnight UTC: show it as a UTC date |
| `status` | text | no | `open` or `closed` |
| `first_seen_at` | timestamptz | no | Fetch time of the first run that saw it |
| `last_seen_at` | timestamptz | no | Fetch time of the latest run that saw it |
| `closed_at` | timestamptz | yes | Fetch time of the run that closed it; set exactly when `status = 'closed'` |
| `missed_runs` | smallint | no | Successful runs in a row without it. It closes at 2 (CLAUDE.md rule 3); a failed fetch doesn't count |
| `in_canada` | boolean | yes | In Canada, or remote and open to people in Canada |
| `in_ontario` | boolean | yes | Names a place in Ontario |
| `remote` | boolean | yes | Remote, by the ATS's workplace type, else the location text |
| `company_name` | text | yes | The employer, when the board holds many (`simplify`); NULL when the board is the employer. Show `COALESCE(company_name, core.companies.name)` (migration 0006) |
| `in_gta` | boolean | yes | Names a place in the Greater Toronto Area; such a posting is also `in_ontario` and `in_canada` (migration 0012) |
| `start_term` | text | yes | An internship's start, "Summer 2027"; NULL: not stated, or not an internship (0012) |
| `duration_months` | smallint | yes | An internship's length: 4, 8, 12 or 16 (0012) |
| `pay_low`, `pay_high` | numeric(12,2) | yes | The structured pay range, in whole units of `pay_currency` per `pay_period` (0012) |
| `pay_currency` | text | yes | ISO 4217: CAD, USD... |
| `pay_period` | text | yes | `hour`, `week`, `month` or `year`. All four pay columns are set together or not at all (a check) |
| `skills` | text[] | yes | Skills an internship's description names, from the dictionary; `{}`: none named; NULL: no description read (SimplifyJobs, or not an internship) (0012) |

- Unique: `(company_id, source_job_id)`.
- Check: `(status = 'closed') = (closed_at IS NOT NULL)`.
- `in_canada`, `in_ontario` and `remote` are judged at load from **every** location field of
  the raw job (`techjobradar/normalize/location.py`), including fields `location` leaves out
  (Greenhouse offices, Ashby addresses, every Workable place). They can't be rebuilt from `location` later. NULL
  means the board hasn't loaded since migration 0003.
- A closed posting that comes back is **reopened**: `status` returns to `open`, `closed_at`
  to NULL, `missed_runs` to 0. `first_seen_at` keeps its first value.

## ops.alerts_sent

One row per posting alerted on a channel (CLAUDE.md rule 4).

| Column | Type | Null | Meaning |
|---|---|---|---|
| `job_id` | bigint | no | The posting (`core.jobs`) |
| `channel` | text | no | Where it is alerted: `telegram` |
| `sent_at` | timestamptz | no | When its message was **queued** in the outbox, not when Telegram accepted it |

- Primary key `(job_id, channel)`: the database itself refuses a second alert for the same
  posting on the same channel.
- Written in the same transaction that puts the message in the outbox (transactional outbox,
  PLAN.md §2 decision 5, `docs/alerts.md`). A row means "alerted, or waiting in the outbox".
  A failed send leaves the row and the message, and the next delivery sends it.
- The only table that can't be rebuilt from the sources: losing it re-sends alerts already
  sent. That is why RDS keeps backups (`docs/aws-setup.md` §4).

## mart views

Views store nothing: each is a query over `core` and `ops`, run when it is read. Every column is
described in its migration (`\d+ mart.<view>` shows it), and every number in `docs/metrics.md`.

| View | One row per | Used by |
|---|---|---|
| `mart.open_jobs` | open posting: employer, workplace, region, intern / co-op and new-grad flags, new this week, for me | the Jobs page, and every view below |
| `mart.market_summary` | (one row) open postings, new this week, for me, data as of | Market |
| `mart.open_by_company` | employer: open postings, of which in Canada | Market, "Who is hiring most?" |
| `mart.open_by_region` | region (5, zeros included): open postings and share | Market, "Where are the jobs?" |
| `mart.open_by_workplace` | workplace type (4, zeros included): open postings and share | Market, "Remote or not?" |
| `mart.board_health` | tracked board: its latest fetch and one health label | Health |
| `mart.intern_jobs` | open internship per area it is in (GTA, Ontario, Canada), with its hourly CAD pay | every intern view |
| `mart.intern_summary` | area: open internships, new this week, and how many state each fact | Interns |
| `mart.intern_by_role`, `mart.intern_by_term`, `mart.intern_by_duration` | area and category: open internships and share | Interns |
| `mart.intern_employers` | area and employer: open internships | Interns, top 15 |
| `mart.intern_pay` | area: hourly CAD pay median and quartiles, from 10 postings | Interns |
| `mart.intern_skills`, `mart.intern_skill_categories` | area and skill (or category): postings naming it, and share of those with a description | Interns |
| `mart.skill_categories`, `mart.intern_areas` | skill and its category; the three areas | lookups |

## Outside the database

| Where | What | Kept |
|---|---|---|
| S3 `raw/<run_id>.tar` | One run's raw API responses, one file per board | 7 days |
| S3 `runs/<run_id>.json` | `{run_id, raw_key, fetch_exit_code}`: fetch finished; starts load | 7 days |
| S3 `outbox/<run_id>-<part>-<first job_id>.json` | An alert message waiting to be sent | until sent |
| S3 `outbox-sent/…` | Sent messages | 30 days |
| CloudWatch Logs `/aws/lambda/techjobradar-*` | JSON logs with run_id, source and company | 14 days |
