# TechJobRadar — Project Plan

**Status:** draft v4, November 2026 (adds dbt and Step Functions, plus optional Airflow and PySpark). Step 1 done on 2026-11-24. Step 2 done on 2026-11-29: discovery v1 over all 107 seeds found 38 companies with a board, and the 33 boards approved on review are fetched. Step 3 done on 2026-11-29: discovery merges four seed sources (2,053 seeds after merging), found 1,889 boards, and 411 are now tracked (376 approved by rule, 35 by me). Step 4 done on 2026-11-30: the database keeps each posting's current state; the first full run loaded 39,965 open postings from 411 boards, and every board matched its API count. The direction changed on 2026-11-30 (see below): a dashboard first, simple analysis, runs on demand. Step 5 done on 2026-11-30: new postings that match `config/alerts.yaml` go to Telegram, each once. The first real alert sent 32 co-op and intern postings in Ontario or remote for Canada, in 2 messages. Next: rework Steps 6–9 with the new direction, then start Step 6. Update this file whenever a decision changes.

## What TechJobRadar is

TechJobRadar is a personal job-market data platform. Every hour it pulls open postings from the public job-board APIs of a watchlist of companies, standardizes them into one schema, and records each posting's lifecycle: when it opened, what changed, and when it closed. It alerts me within the hour when a new posting matches what I'm looking for. Once a day it analyses the market: which skills are in demand, what salary ranges are posted, and how long roles stay open.

## Why it exists

- **I use it myself.** I'm looking for data engineering and backend internships in Toronto.
- **The data is real.** Every posting comes from official public APIs, not simulated data.
- **It must run on a schedule.** A posting disappears from the API when it closes, so history only exists if the pipeline captured it at the time. History starts the day the pipeline starts, which is a reason to deploy early.

## Steps at a glance

| Step | Goal | Done when | Phase in this plan |
|---|---|---|---|
| 1 ✅ | Set up: repo, Docker PostgreSQL, CI, Claude Code | The code connects to the local database and CI is green | Phase 0 |
| 2 ✅ | Fetch: discovery v1 finds the ATS boards for my ~20 seed companies; pull their postings from Greenhouse, Lever and Ashby; save the raw responses | One manual run shows real postings from every company with a supported board | Phases 0–1 |
| 3 ✅ | Grow the pool: one bulk discovery run over my ~100-name Canada list, the SimplifyJobs GitHub lists, the yc-oss directory and links found by search, with auto-approval rules | A few hundred candidates found; the approved ones are tracked | Phase 1 |
| 4 ✅ | Remember: load into PostgreSQL, compare with the last run, keep each posting's current state and mark it open or closed (no history) | Two runs in a row change nothing; a posting closes only after two misses | Phase 1 |
| 5 ✅ | Alert: send new matching postings to my phone | I receive the first real alert | Phase 1 |
| 6 | Automate on AWS: hourly fetch, daily discovery, alarms, README. This is v0.1, the version I apply with | It runs for three days with my laptop off | Phase 2 |
| 7 | Market analytics: extract skills, role, seniority and salary; build the daily and weekly metric tables with dbt | Every question in §4.1 can be answered with one query | Phase 3 |
| 8 | Warehouse and BI: Redshift Serverless for analytics (same dbt project), a Step Functions chain for the daily load, Tableau over ODBC, plus a Python ODBC check | A Tableau dashboard reads live from Redshift through the ODBC driver | Phase 3 |
| 9 | Web app: Figma wireframes → React + FastAPI, deployed on AWS | The live site matches the wireframes and shows real data | Phase 4 |
| 10 | More sources: SmartRecruiters, Workable, and Workday for the banks if confirmed | Each new source is added without changing core code | Phase 4 |

**Workday moves up (decided 2026-11-29).** The rule was: if Step 3 shows many of my target companies on Workday, do Step 10 right after Step 6. It did. Among the target companies Step 2 couldn't find and whose system is known, Workday is the most common (15 of 34, mostly banks, insurers, pension funds and large tech companies), and in the SimplifyJobs lists Workday carries 3–5 times as many Canadian postings as Greenhouse, Lever and Ashby together. So Step 10's Workday part comes right after Step 6.

**Direction (decided 2026-11-30).**
- The goal is a dashboard of the postings open right now, plus alerts.
- The database keeps only each posting's current state, with no history.
- Market analysis is secondary and stays very simple: counts computed from the current postings.
- TechJobRadar runs on demand (`make run` when I want it), not as a continuously operated service, because the budget is small.
- Steps 6–9 still assume hourly runs on AWS, Redshift and Tableau. Rework them with this direction before starting Step 6.

**Every step follows the same loop:** new Claude Code conversation → plan mode → I approve → build and test → commit → summary for me.

---

## 1. Sources

| Phase | Source | Access | Notes |
|---|---|---|---|
| 1 | Greenhouse Job Board API | Public, no key | `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`. Add `&pay_transparency=true` for pay ranges: it works on the list endpoint too, although the docs mention it only for single jobs (checked 2026-11-29, see `docs/sources.md`). |
| 1 | Lever Postings API | Public, no key | `GET https://api.lever.co/v0/postings/{company}?mode=json`. Sites on Lever's EU instance (`api.eu.lever.co`) are out of scope, since the target market is Canada. |
| 1 | Ashby Job Postings API | Public, no key | `GET https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=true` |
| 4 | SmartRecruiters Posting API | Public, no key | List: `GET https://api.smartrecruiters.com/v1/companies/{company}/postings?limit=100&offset={n}`; detail: `GET .../postings/{id}`. The company ID is the path segment of `jobs.smartrecruiters.com/{company}` and is case-sensitive. An unknown company returns `totalFound: 0`, not a 404. There is no pay field; pay, when stated, is in the description text. |
| 4 | Workable public jobs endpoint | Public, no key | Confirm the exact endpoint when onboarding and document it in `docs/sources.md`. |
| 1 | YC companies via the yc-oss directory | Public JSON copy of the YC company directory | A seed for the discovery job (§1.1): find YC companies that are hiring, then poll their own ATS board. Work at a Startup itself has no official API; don't scrape it. |
| 5 | Adzuna API | Free developer key | Aggregator with broader coverage (larger employers); requires cross-source dedup |
| 4 | Workday career sites (for the banks, if discovery confirms they use it) | No official API | Unofficial; a few target employers only, daily at most; expect it to break |

**Phase 0:** verify every endpoint and parameter against current docs before writing code that depends on it.

**Being a good citizen:**
- Poll hourly at most.
- Call list endpoints every hour, and fetch a posting's detail only when it is new or changed (§4).
- Send a User-Agent that names the project and gives a contact email.
- Back off on 429 and 5xx responses.
- Never republish full job descriptions. The web app shows title, company, location, extracted skills, salary, and a link to the original posting.

### 1.1 Finding companies: the discovery job

The watchlist should grow to a few hundred companies quickly, without copying lists by hand. One bulk run bootstraps the pool; after that, a daily discovery job processes only new or changed seeds. Candidates that pass the auto-approval rules are tracked right away; the rest wait for my review. This is the "connect potential new partners" task in miniature.

**Seeds,** highest priority first (details in `docs/sources.md`):
- My own curated Canada list: about 100 company names in `config/seeds.yaml`. Step 3 decided against looking up a careers page for every name: the other sources are links already. Of the 69 names Step 2 couldn't find, 5 turned up under other tokens through the other sources, 15 use Workday, 13 use other systems, and 35 are unknown.
- Links found by searching each ATS's job-board domain for Canadian places (for example Ashby + "Toronto"), kept by hand in `config/seed_links.txt`.
- The SimplifyJobs new-grad and internship lists on GitHub (`simplify_lists` in `config/discovery.yaml`). Every posting's link names a board, open or closed.
- The yc-oss directory, filtered to the Canada region (`yc_oss`). It has names only, so its boards are guessed.

When several sources name the same board, or the same company for name-only seeds, it is probed once, under the name of the highest source. Boards already in the watchlist are not probed.

**Steps:**
1. Extract (company, ATS, token) from any link that matches a known pattern: `boards.greenhouse.io/{token}`, `job-boards.greenhouse.io/{token}`, `jobs.lever.co/{slug}`, `jobs.ashbyhq.com/{name}`, `jobs.smartrecruiters.com/{id}`, `apply.workable.com/{subdomain}`. Links to systems we don't fetch yet (Workday's `*.myworkdayjobs.com`, Lever's EU `jobs.eu.lever.co`) are reported as unsupported, not probed.
2. For seeds that are only a name, generate a few candidate tokens (lowercase, no spaces, hyphenated) and probe each ATS.
3. Decide whether a board exists using rules that differ per ATS. In Phase 0, record what each ATS returns for a board that doesn't exist. SmartRecruiters returns `totalFound: 0` instead of a 404, so it needs a second signal before a company counts as found.
4. Write the results to a candidates file in `data/discovery/`, one pasteable line per board with review hints. (The files are the record. A `core.company_candidates` table is added only if a later step needs one.)
5. Apply the auto-approval rules in `config/discovery.yaml`. A board is approved automatically when it has at least `min_canada_postings` (1) postings in Canada or remote for Canada **and** its token was read from a link, not guessed from a name (`allow_guessed_tokens: false`), because a guessed token can belong to another company with the same name. Approved boards are written to `config/watchlist.auto.yaml` (gitignored, rewritten on every run), which `make fetch` reads together with `config/watchlist.yaml`. The candidates file sorts every board into `auto_approved`, `needs_review`, `no_canada_jobs` or `already_watched`; I approve a board under review by copying its line into `config/watchlist.yaml`. Nothing is rejected automatically.

**Politeness:** probe slowly: at most one request per second per ATS. Probes take turns between the three ATSs, so the bulk run over about 2,000 seeds took 29 minutes. Each probe is saved as soon as it ends (`data/discovery/probed.jsonl`), so a stopped run resumes where it stopped, and later runs probe only seeds that are new, failed last time, or were last probed more than 30 days ago. Running discovery more often doesn't find more companies; new seeds do.

**Not yet:** there is no way to drop a board approved by rule that came from the SimplifyJobs lists, short of changing the rules. A board from `seed_links.txt` is dropped by commenting out its line. Add an ignore list when one is needed.

---

## 2. Architecture

```
EventBridge Scheduler (hourly)
        |
        v
Lambda "fetch" (no VPC) ---> each tracked board's public API
        |  raw JSON, one object per company per run
        v
S3 raw/ ------(S3 event)------> Lambda "load" (in VPC; S3 via gateway endpoint)
                                parse -> standardize -> upsert -> close missing
                                        |
                                        v
                                RDS PostgreSQL
                                schemas: raw / staging / core / mart / ops
                                        |
                                        |  new jobs matching my alert rules
                                        v
                                S3 alerts/ --(S3 event)--> Lambda "notify" (no VPC)
                                                           -> email (SNS) or Telegram

Daily:   refresh marts (skills, salaries, time-to-close) -> FastAPI -> React
Always:  CloudWatch Logs -> metric filters -> alarms -> SNS email
```

**Local first.** The same code runs on a laptop with Docker PostgreSQL before anything moves to AWS.

### Design decisions

Each decision gets an ADR in `docs/decisions/`.

**1. Hourly for every source, not every 5 minutes.**
Hourly is enough to apply the same day, and it is about 24 requests per board per day, which is polite.

**2. One PostgreSQL database with layered schemas; no hot/cold split yet.**
The data is small: thousands to tens of thousands of rows. A separate serving store would add a sync process for no benefit.
- First fix for a slow dashboard: materialized views and indexes.
- Revisit a split only if the dashboard is still slow after that, or history grows to millions of rows.

**3. Store the current state only (decided 2026-11-30).**
- PostgreSQL keeps one row per posting with its latest fields, and marks a posting that disappears as closed. There are no versions or change events.
- Raw responses are stored gzip-compressed (`.json.gz`, 7–19× smaller; a 411-board run is about 51 MB) for debugging and reloading.
- The raw files are the only history: kept locally, and in S3 with a 30-day expiry if Step 6 uses AWS.
- Storing only the current state is small: 39,965 postings take 23 MB.

**4. Three Lambdas, with S3 as the bridge.**
A Lambda inside a VPC can't reach the internet or most AWS APIs without a NAT gateway, which is billed by the hour.
- "fetch" (calls the job boards) and "notify" (sends alerts) run outside the VPC.
- "load" (writes to RDS) runs inside the VPC.
- S3 connects them through a free gateway endpoint and S3 events.

**5. Alerts are idempotent (built in Step 5, `docs/alerts.md`).**
- Each posting is alerted at most once per channel. `ops.alerts_sent` records every alert, and its primary key (job_id, channel) refuses a second one.
- Each Telegram message is sent in one transaction: insert its postings' rows, send, commit.
  - A failed send rolls back, so the next run sends those postings.
  - A second run at the same moment fails on the primary key before it sends.
- Exactly once isn't possible with an outside service. If Telegram accepted a message but its answer was lost, the next run sends it again.
- Committing first and sending after would lose alerts whenever Telegram is down. A rare duplicate is the smaller harm.

---

## 3. Data model

Built in Steps 4 and 5 (`sql/migrations/`, where every column is described):

| Table | Purpose |
|---|---|
| `core.companies` | One row per job board: company_id, source, board_token, name, last_run_id (the newest run loaded; that run and older ones are skipped), empty_since (when a suspicious empty began) |
| `core.jobs` | One row per posting, holding its latest fields: company_id, source_job_id, title, location, department, employment_type and workplace_type (as the ATS writes them), url, posted_at, status (open / closed), first_seen_at, last_seen_at, closed_at, missed_runs. Step 5 added in_canada, in_ontario and remote: where the posting is, judged at load from every location field of the raw job |
| `ops.alerts_sent` | One row per posting alerted on a channel: job_id, channel, sent_at (Step 5) |

A new column fills itself on the next run, because every load overwrites the postings it sees. Step 5's location columns fill that way.

Added only when a step needs them:
- `ops.ingestion_runs`, `ops.dq_results`, `core.company_candidates`, a skills dictionary and mart views, if the reworked later steps still need them. For now the raw files and JSON logs record every fetch and load.

---

## 4. Pipeline rules

- **Run status per company.** Every fetch records success, empty or failed, in the raw file and the JSON log.
- **List first, details on demand.** Every hour, call only the list endpoints. Fetch a posting's detail (full description) only when it is new or its list-level fields changed. For SmartRecruiters this turns one request per posting into about one request per hundred postings. Greenhouse, Lever and Ashby already return descriptions and pay in the list response, so they need one request per board per run.
- **Closing rule.** A posting is closed only after it is missing from two consecutive *successful* runs of that company. A failed or not_found run never closes anything, and doesn't count. `core.jobs.missed_runs` counts the misses; seeing the posting again resets it.
- **Suspicious empty.** If a company had five or more open postings and suddenly returns zero:
  - the load logs a warning, reports "Needs a look", exits with 1, and closes nothing;
  - if the board is still empty 24 hours after the first empty response, the empty is believed, and its postings start counting misses (decided 2026-11-30). With on-demand runs, 24 hours usually pass between two runs.
- **Reopen.** If a closed posting's source_job_id comes back, the posting is open again.
- **Changes.** A posting's fields are overwritten on every run. What changed is not recorded (decided 2026-11-30).
- **Idempotent loads.** Each raw file is loaded in one transaction. A file whose run, or a later one, is already loaded for its board is skipped, so loading a file twice changes nothing. Every stored time comes from the file's fetch time, never the clock.
- **Normalization.**
  - Step 4 stores each field as the ATS writes it, only tidied: whitespace, and one spelling for workplace types. A job without an id or title is left out and logged with the reason.
  - Location (Step 5): three facts per posting, in_canada, in_ontario and remote (`techjobradar/normalize/location.py`).
    - Each trusts a structured field first: Lever's country, Ashby's address country and region, the workplace type.
    - Then it reads the location texts, including Greenhouse's offices, which the stored location leaves out.
    - City and province columns wait until a step needs them.
  - Employment type and seniority: derive from structured fields first, then from the title.
- **Salary.**
  - Use structured compensation fields where they exist (for example, Ashby); otherwise parse the description text.
  - Keep the raw text alongside the parsed values.
  - Normalize to an annual amount only under a documented assumption (for example, hourly × 2,080), and flag the result as converted.
  - Report how many Ontario postings show no pay range. Do not label any employer as non-compliant, since company size is unknown.
- **Skills.**
  - A dictionary in `skills.yaml` with word-boundary matching, plus explicit special cases: Go, R, C#, C++, .NET, and Java vs JavaScript.
  - Measure precision and recall on a hand-labelled sample of 50 postings, and record the numbers in the docs.
- **Alert rules (`config/alerts.yaml`, built in Step 5; see `docs/alerts.md`).**
  - A posting is sent when all four hold:
    - its title contains one of `roles`;
    - it contains one of `levels`, if any are listed;
    - it contains none of `exclude`;
    - one of the `places` switched on fits it (canada, ontario, remote_canada, remote_anywhere).
  - For now (decided 2026-11-30): co-op and intern tech roles in Ontario or remote for Canada, and no remote roles outside Canada. That matched 32 open postings.
  - "New" means not sent yet. The first run sends every posting that matches today, and a rule change sends the postings that start matching.
- **Resilience.** Timeouts on every request; exponential backoff with jitter; a per-source concurrency limit. A failing source is marked failed for the run and never blocks the others.
- **Reconciliation.** After each load, the open postings stored as seen in a run must equal the valid postings the API returned. Postings missed once stay open, so they are not counted. Checked by hand on 2026-11-30: all 411 boards matched. Not automated yet.
- **Data-quality rules.**
  - Required fields are present.
  - URLs are valid.
  - The location parse rate stays above a threshold.
  - salary_min ≤ salary_max.
  - No duplicate (source, source_job_id).
  - Freshness: every active company has a successful run within the last 3 hours.
  - Daily volume is checked against the trailing 7-day median (warning only).

### 4.1 Market analytics

**Being simplified (decided 2026-11-30):** analysis is secondary and must stay simple. When Steps 7–8 are reworked, this list shrinks to simple counts from the current postings: by company, location and workplace type, and new this week from `first_seen_at`.

The marts must answer these questions:

| Question | Metric |
|---|---|
| Which skills are most in demand? | Share of open postings that mention each skill, overall and by role category |
| Which skills are rising? | Week-over-week and 4-week change in that share |
| Which kinds of job are growing? | Open and new postings per week by role category: data engineering, analytics engineering, data science / ML, backend, full-stack, frontend, cloud / DevOps, other |
| Where are the jobs? | Open postings by location: Toronto / GTA, rest of Ontario, other provinces, remote-Canada |
| What level are they? | Open postings by seniority: intern / co-op, new grad / junior, mid, senior and above |
| Which industries are hiring? | Open postings by seed category (banks, fintech, Canadian tech, US tech, and so on) |
| Who is hiring most? | Top companies by new postings this month; companies that started or stopped hiring |
| What does it pay? | Median, 25th and 75th percentile of the posted-range midpoint, by role category × seniority × location; share of postings with a pay range |
| How long do roles stay open? | Median days from first seen to closed, by role category and company; reposted roles |
| Which skills go together? | Most common skill pairs within each role category |
| What's open for me? | Open intern and co-op roles that match my alert rules, and how many are new this week |

**Metric rules** (written out in `docs/metrics.md`):
- Shares and rates are total numerator ÷ total denominator, never an average of per-group rates.
- Salaries use medians and percentiles, not means. Hourly pay is converted only under the documented assumption and flagged.
- A number is shown only when it rests on at least 10 postings; smaller groups show "not enough data".
- Weeks run Monday to Sunday. A posting counts as new in the week of its first_seen_at.
- Applicant counts aren't available from public job-board APIs, so they are not tracked.

---

## 5. Phases

Dates are targets. **v0.1, at the end of Phase 2, is the version for the résumé, and the point where I start relying on it for my own search.**

### Phase 0 — Setup (Nov 23–25)

**Build:**
- Repo, `CLAUDE.md`, Docker PostgreSQL, Makefile, and CI (ruff + pytest).
- A first watchlist of 20–30 companies, built with a first version of the discovery script (§1.1): my own list of names plus the links in one GitHub internship list. I review the candidates by hand.
- Record what each ATS returns for a board that doesn't exist.
- Call each API by hand and save sample responses as test fixtures.
- Write `docs/sources.md`.

**Done when:** every watchlist company returns data from its API by hand, and the fixtures are committed.

### Phase 1 — Local pipeline (Nov 25–30)

**Build:**
- Three connectors behind one base interface.
- One bulk discovery run over every seed source, with the auto-approval rules (Step 3, done).
- Normalization and the schema (Step 4, done).
- Loading each posting's current state, the closing rule, and suspicious-empty handling (Step 4, done).
- Alerts by Telegram from local runs (Step 5, done).
- `techjobradar run` CLI (Step 4, done; alerts joined it in Step 5).
- Fixture-based tests, including closing and reopening scenarios.

**Learn:** REST and JSON, schema design, state diffing, SCD type 1 (current state only), idempotency, transactions, pytest.

**Done when:**
- Running twice in a row changes nothing.
- A posting removed from a fixture closes only after two successful runs.
- An empty response with a previous count of 5 or more closes nothing and raises an alert.

### Phase 2 — AWS, then v0.1 (Dec 1–6)

**Build:**
- AWS Budgets alert first.
- S3 (`raw/` and `alerts/`, with lifecycle rules).
- Three Lambdas as container images.
- EventBridge Scheduler: fetch hourly, discovery daily.
- RDS PostgreSQL.
- SSM Parameter Store for the "notify" Lambda's secrets; encrypted environment variables (or RDS IAM auth) for "load", since SSM isn't reachable from inside the VPC without paid endpoints.
- CloudWatch metric filters and alarms → SNS: failed runs, suspicious empties, and no successful run in 3 hours.
- Docs: README, `docs/runbook.md`.

**Learn:** IAM roles and least privilege, Lambda packaging, VPC basics (and why this design avoids NAT), S3 events, EventBridge, CloudWatch alarms.

**Done when:**
- It runs unattended for three days.
- A real alert reaches my phone.
- A forced failure triggers an alarm email.
- The runbook covers every alarm.

### Phase 3 — Market analytics, warehouse and BI (Steps 7–8)

**Build (Step 7, analytics):**
- Skill, role-category, seniority and salary extraction, with skill precision measured on the labelled sample.
- Daily and weekly marts built with dbt (staging → intermediate → marts), with dbt tests (unique, not null, accepted values, relationships) and dbt docs for lineage. They answer every question in §4.1 and follow the metric rules.
- A daily digest email and a weekly market summary.
- Indexes and a materialized view for the slowest mart query, with EXPLAIN ANALYZE before and after.

**Build (Step 8, warehouse and BI):**
- A daily export of the core tables from PostgreSQL to S3 as Parquet.
- Redshift Serverless on the free trial. Load with `COPY` from S3 into staging tables, then `MERGE` into the main tables. Put sort keys on date columns, and rebuild the marts in Redshift. PostgreSQL stays the operational database; Redshift is the analytics warehouse.
- The same dbt project runs against Redshift by switching its target.
- An AWS Step Functions state machine runs the daily chain: export to S3 → `COPY` → `MERGE` → `dbt run` → `dbt test`, with an alarm on failure. dbt runs as a Lambda container image, or as a small Fargate task if Lambda's limits get in the way.
- ODBC: install the Amazon Redshift ODBC driver, set up a DSN, and prove it works with a small `pyodbc` script that queries the marts.
- Tableau Desktop (free edition) connected to Redshift through the ODBC driver, with two dashboards:
  - a market dashboard (skills, role trends, locations, salaries);
  - a pipeline-health dashboard.
- Screenshots and a short screen recording in the README, since this edition can't publish to Tableau Public.
- Optional: Excel reading a mart through the same DSN; a public Tableau Public version fed from a daily Google Sheets export.

**Learn:** text extraction and how to measure it; SQL window functions, percentiles, materialized views and query plans; dbt; columnar warehouses, `COPY` / `MERGE` and sort keys; workflow orchestration with Step Functions; ODBC drivers and DSNs; Tableau.

**Done when:**
- Every §4.1 question has a query, a chart, and a number that matches a hand check.
- A Tableau dashboard reads live from Redshift through ODBC.
- The slow query has a recorded before and after.
- `dbt test` passes in CI and in the daily chain.

### Phase 4 — Web app and more sources (Steps 9–10)

**Build (Step 9, web app):**
- Figma wireframes for four pages:
  - New jobs (filters, link to apply);
  - Companies (activity over time);
  - Market (skills, roles, locations, salaries);
  - Pipeline monitor (run history, source health, errors).
- React (TypeScript if comfortable) built from the wireframes, with FastAPI serving the marts.
- Deployment: frontend on S3 + CloudFront, backend as a container, and a live URL in the README.
- The README shows each wireframe next to its finished page.

**Build (Step 10, more sources):**
- SmartRecruiters and Workable, onboarded using the `add-source` skill and `docs/adding-a-source.md`.
- Workday for the banks, if discovery confirmed they use it. The endpoints are unofficial: poll daily at most, and expect breakage.

**Learn:** turning a design into components, API design, React data fetching, static hosting and CDNs, deploying containers.

**Done when:**
- The live site matches the wireframes and shows real data.
- SmartRecruiters and Workable were added without changing core code.
- If Workday is added, a change in its page format fails loudly instead of silently loading nothing.

### Phase 5 — Stretch (only if time)

- Adzuna, with cross-source dedup (the same role found via the aggregator and via the company's own board).
- Infrastructure as code (Terraform or AWS SAM) for everything built by hand in Steps 6 and 8.
- Airflow running locally in Docker, with one DAG that mirrors the Step Functions chain, to learn the most widely used orchestrator.
- A PySpark version of one mart, run locally, to compare with the SQL version.

---

## 6. How this maps to the co-op's Phase 2 work (private: remove before the repo goes public)

| Their requirement or deliverable | Where it shows up here |
|---|---|
| Connect new partners | Each ATS is a partner; SmartRecruiters and Workable are real onboardings; the discovery job finds new companies to connect |
| Standardize transformation logic across partner APIs | One job schema from three or more different JSON shapes |
| Reusable modules for onboarding | Connector base class, `adding-a-source.md`, `add-source` Claude Code skill |
| Onboard partners without APIs | YC via directory discovery; optional Workday |
| Daily monitoring, error handling, alerts | `ops.ingestion_runs`, suspicious-empty detection, CloudWatch alarms |
| Data-quality checks | DQ rules and reconciliation every run |
| SQL optimization | Indexes and a materialized view, measured before and after |
| Dashboards validated against source | Pipeline monitor; stored open count = API count |
| Documentation | Runbook, data dictionary, metric definitions, dbt docs, source docs, ADRs |
| Ingestion into Redshift; Redshift table design | Step 8: `COPY` / `MERGE`, sort keys, marts rebuilt in Redshift |
| Connect to external databases over ODBC | Step 8: Redshift ODBC driver, DSN, Python check, Tableau over ODBC |
| Update Tableau dashboards with new KPIs | Step 8: market and pipeline-health dashboards |
| Translate design mockups into working code | Step 9: Figma wireframes → React, shown side by side in the README |
| Write and deploy web applications; React calling a backend API | Step 9: React + FastAPI on AWS with a live URL |

---

## 7. Repo layout

```
techjobradar/
├── README.md
├── PLAN.md
├── CLAUDE.md
├── DEVLOG.md
├── Makefile
├── pyproject.toml
├── docker-compose.yml
├── .env.example
├── config/
│   ├── watchlist.example.yaml   # the real watchlist.yaml is gitignored
│   ├── alerts.example.yaml      # the real alerts.yaml is gitignored
│   ├── seeds.example.yaml       # discovery seeds; the real seeds.yaml is gitignored
│   ├── seed_links.example.txt   # links found by search; the real seed_links.txt is gitignored
│   ├── discovery.yaml           # auto-approval rules and the lists discovery reads
│   ├── watchlist.auto.yaml      # boards approved by rule; written by discovery, gitignored
│   └── skills.yaml
├── techjobradar/
│   ├── connectors/              # greenhouse.py, lever.py, ashby.py, smartrecruiters.py, workable.py, base.py
│   ├── discovery/               # seed sources, merging, token probing, approval, candidates
│   ├── normalize/               # location (the Canada check), employment type, salary, skills
│   ├── load/                    # load raw files into current state; closing rule
│   ├── quality/                 # DQ rules + reconciliation
│   ├── alerts/                  # rules (matching), telegram (messages), notify (send once)
│   ├── ops/                     # runs, logging
│   └── cli.py
├── sql/                         # numbered migrations + mart views
├── dbt/                         # dbt project: staging, intermediate, marts (Step 7)
├── warehouse/                   # Redshift DDL, COPY / MERGE scripts (Step 8)
├── bi/                          # Tableau workbook and screenshots (Step 8)
├── design/                      # Figma wireframe exports (Step 9)
├── aws/                         # Lambda handlers and Dockerfiles
├── backend/                     # FastAPI (Phase 3)
├── frontend/                    # React (Phase 3)
├── tests/fixtures/              # saved API responses
├── scripts/                     # one-off checks, such as api_samples.sh
├── data/                        # gitignored: raw/, discovery/, logs/, samples/
├── docs/
└── .claude/                     # skills/, agents/, settings.json
```

**Privacy.** Keep the watchlist, discovery seeds and alert rules out of the public repo. They show exactly where I'm applying.

---

## 8. Documentation

| File | Contents |
|---|---|
| `README.md` | The problem, what's real, architecture, quickstart, screenshots, findings |
| `docs/sources.md` | Each source: endpoint, fields, limits, terms, quirks |
| `docs/alerts.md` | Telegram setup, the alert rules, and how each posting is sent once |
| `docs/data-dictionary.md` | Every table and column |
| `docs/metrics.md` | Definition of every §4.1 metric, plus the metric rules |
| `docs/adding-a-source.md` | Step-by-step guide for onboarding a new source |
| `docs/runbook.md` | For each alarm: what it means, what to check, how to fix it |
| `docs/decisions/` | One ADR per decision in §2 |
| `DEVLOG.md` | Real problems: symptom, cause, fix, how it was found, and whether AI-written code was involved |

---

## 9. Working with Claude Code

- Plan mode first for every phase.
- One feature per branch, small commits, PR descriptions with test evidence.
- Learning mode for the diff and closing logic, salary parsing, and skill matching.
- **Skill:** `.claude/skills/add-source/`
- **Subagent:** `.claude/agents/data-reviewer.md`, which checks for silent row loss, missing tests, and unsafe closing logic.
- **Hooks:** ruff after Python edits (`.claude/hooks/ruff-check.sh`). pytest runs at the end of each small step instead, because it is slow and needs the database. Permission rules block reading and editing `.env`; the personal config files stay readable, by decision.

---

## 10. Cost guardrails

- Create the Budgets alert before any other resource.
- No NAT gateway.
- S3 lifecycle rules on `raw/`.
- One small single-AZ RDS instance.
- Hourly Lambdas at this size cost close to nothing.
- Redshift only from Step 8, on the free trial. Set a reminder before the trial ends, and delete the workgroup when done.

---

## 11. v0.1 checklist

- [ ] Three sources load hourly on AWS without supervision
- [x] Re-running a load is idempotent (test + demo)
- [x] Closing, reopening and suspicious-empty rules are tested
- [x] New matching postings reach my phone, once each (from local runs; on AWS in Step 6)
- [ ] Every run is logged, with DQ and reconciliation results
- [ ] Failures raise alarms, and the runbook covers them
- [ ] README, sources doc and data dictionary are written
- [ ] CI is green; no secrets or personal config in the repo

---

## 12. Five-minute demo

1. Architecture diagram.
2. An alert arriving for a real new posting.
3. One posting's lifecycle: opened → missing once → closed, and reopened when it comes back.
4. A suspicious-empty run: alarm fired, nothing closed, and the runbook entry for it.
5. The Tableau market dashboard reading live from Redshift, and one wireframe next to its finished page.
6. One real bug from `DEVLOG.md`.
