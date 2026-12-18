# CLAUDE.md

## Project

TechJobRadar is an hourly pipeline on AWS that tracks job postings from public ATS job-board APIs (Greenhouse, Lever, Ashby and Workable; SmartRecruiters and others were checked and left out, `docs/sources.md`), plus the postings in the SimplifyJobs lists on systems it doesn't fetch directly, such as Workday (its terms forbid fetching its sites) and SmartRecruiters. It keeps each posting's current state in PostgreSQL, alerts me to new matching roles, and shows the open postings with simple counts on a dashboard. **PLAN.md is the source of truth for scope and phases.**

## About me and how to work with me

- I'm a graduate student learning data engineering. I use this tool for my own job search, and I must be able to explain every design decision in an interview.
- I may write to you in Chinese. Always write code, comments, commit messages and docs in English.
- For anything beyond a trivial change:
  1. Start in plan mode.
  2. List the steps and the files you'll touch.
  3. Wait for my approval before writing code.
- After each change, tell me briefly:
  - what changed and why;
  - how it was tested;
  - one concept worth learning, with a link to official docs.
- Prefer the simplest approach that works. If there are two reasonable approaches, pick the one you recommend and name the other in one line; don't ask.
- Ask me only when a choice costs money or adds a dependency, affects my job search, or changes PLAN.md.
- Work in chunks: one complete piece (code, tests, docs) per stop, not many small steps.
- If you're unsure how an API, AWS service or library behaves, say so and check the docs instead of guessing.

## Stack

- **Local environment:** conda env `techjobradar` (Python 3.13). Don't create virtualenvs.
- **Pipeline:** Python 3.13, httpx, pydantic, PyYAML, psycopg 3, boto3 (on AWS)
- **App:** FastAPI with psycopg, no ORM (Step 8)
- **Tests and lint:** pytest, respx, ruff
- **Database:** PostgreSQL 16 (Docker locally, RDS on AWS)
- **Transformations:** plain SQL views in `sql/` (Step 8)
- **AWS:** S3, Lambda (container images), EventBridge Scheduler, RDS, CloudWatch, SNS, SSM Parameter Store, Budgets (Step 6)
- **Frontend:** React + Vite (Step 8)
- **Design:** Figma wireframes (Step 8)
- **Stretch only:** Redshift Serverless, Tableau over ODBC, dbt (PLAN.md Phase 5)

## Commands

These are the intended targets. Create them in Phase 0 and keep this list accurate.

- `make setup` — install dependencies into the active conda env (Python, and the dashboard's npm packages; Node 24 is installed in the env with `conda install -c conda-forge nodejs=24`), create `.env`, start Docker services
- `make db-up` / `make db-down` — start or stop local PostgreSQL (data stays in a Docker volume)
- `make db-migrate` — apply `sql/migrations` in order
- `make run` — one full local cycle: `make fetch`, then `make load`, then `make alert` (skipped, with a note, if there is no `config/alerts.yaml`)
- `make discover` — find job boards from every seed source (`config/seeds.yaml`, `config/seed_links.txt`, the SimplifyJobs lists and yc-oss in `config/discovery.yaml`, and the boards already in `config/watchlist.auto.yaml`), probe only seeds that are new, failed last time, were last probed over 30 days ago, or were probed by name before an ATS that names are tried on was added (`data/discovery/probed.jsonl`; Workable boards come from links only; a failed probe keeps the seed's last complete one), write the boards that pass the auto-approval rules to `config/watchlist.auto.yaml`, and write the candidates to `data/discovery/` for review
- `make api-samples` — call each job-board API once for a real board and once for a missing one, with `TJR_CONTACT_EMAIL` from `.env`, and save the responses to `data/samples/` (`scripts/api_samples.sh`; how to use them: `docs/sources.md`, "How to re-check")
- `make fetch` — fetch every board in `config/watchlist.yaml` and `config/watchlist.auto.yaml` once and save the raw responses to `data/raw/` (JSON logs go to `data/logs/`)
- `make load` — load every raw file in `data/raw/` not loaded yet into PostgreSQL (`core.companies`, `core.jobs`), oldest run first; exits with 1 on a suspicious empty board or a file that couldn't be loaded
- `make alert` — queue each open posting that matches `config/alerts.yaml` and wasn't alerted before (recorded in `ops.alerts_sent`, message in `data/outbox/`), then send everything in the outbox to Telegram; exits with 1 if a message couldn't be queued or sent (it is tried again next run). Setup: `docs/alerts.md`
- `make alert-preview` — print what `make alert` would send; sends and records nothing, and needs no Telegram settings
- `make telegram-chat-id` — check the bot token, print the bot's link, and show the chat id of everyone who messaged it lately, for `TJR_TELEGRAM_CHAT_ID` in `.env`
- `make image` — build the arm64 Lambda image locally (`aws/Dockerfile`); free
- `make lambda-try` — build the image, run it with the Lambda Runtime Interface Emulator and invoke its migrate handler on a throwaway local database
- `make deploy` — push the image to ECR (tagged with the commit; refuses uncommitted changes) and point the five Lambdas at it (api once it exists). Changes AWS
- `make deploy-web` — build the dashboard and publish it to `$TJR_SITE_BUCKET`, then invalidate CloudFront's cache (`$TJR_DISTRIBUTION_ID`). Changes AWS
- `make create-functions` — create the fetch, load and notify Lambdas once (migrate is created by hand), with log retention; skips functions that exist. Changes AWS
- `make create-alarms` — create the log metric filters and the five CloudWatch alarms that email the SNS topic `tjr-alarms`; safe to run again. Changes AWS
- `make database-url` — set `DATABASE_URL` on the load, migrate and api Lambdas from the RDS endpoint and the password in SSM, without showing it. Run after creating them or changing the password. Changes AWS
- `make upload-config` — upload `config/watchlist.yaml`, `watchlist.auto.yaml` and `alerts.yaml` to `s3://$TJR_BUCKET/config/`. Changes AWS
- `make api` — serve the dashboard's read-only API on http://localhost:8000 from the local database; its documentation is at `/docs`
- `make web` — serve the dashboard on http://localhost:5173 with live reload; run `make api` alongside it, since `/api` is forwarded there
- `make web-check` — lint the dashboard (oxlint) and build it into `frontend/dist`, as CI does
- `make check-counts` — recompute the Market numbers straight from `core.*` (`sql/check_counts.sql`) in the local database, to compare with the dashboard
- `make test` — needs local PostgreSQL; database tests use a throwaway `<database>_test`, never your data
- `make lint`

## Hard rules

1. **No secrets or personal config in git.**
   - Never commit secrets, `.env`, `config/watchlist.yaml`, `config/watchlist.auto.yaml`, `config/seeds.yaml`, `config/seed_links.txt` or `config/alerts.yaml`; commit the `.example` versions instead.
   - Don't read `.env`.
2. **Every load is idempotent.** Running the same cycle twice leaves identical tables. Every loader needs a test that proves this.
3. **Closing is conservative.**
   - Never close postings for a company whose fetch failed.
   - Close only after a posting is missing from two consecutive successful runs.
   - A sudden zero after five or more open postings is `suspicious_empty`: alert and close nothing.
4. **Each posting is alerted at most once.** Record every alert in `ops.alerts_sent`.
5. **Be a polite client.**
   - Poll hourly at most.
   - Send a User-Agent with the project name and a contact email.
   - Call list endpoints hourly; fetch details only for new or changed postings.
   - Use timeouts on every request.
   - Back off with jitter on 429 and 5xx.
   - Respect each source's terms.
   - Never scrape sources that have no public API unless PLAN.md explicitly allows it.
6. **Don't republish job descriptions.** Store them for analysis only. The app shows title, company, location, extracted fields and a link to the original posting.
7. **Ask before adding cost or dependencies.** Ask before adding a dependency, creating any AWS resource, or doing anything that can cost money, and state the expected cost. Never create a NAT gateway.
8. **Never drop rows silently.** Rows that fail validation are recorded with a reason.
9. **Discovery approves only by rule.** A candidate is tracked automatically only if it passes the rules in `config/discovery.yaml`; everything else waits for my review. Probe slowly. After the bulk run, probe only new or changed seeds, once a day.
10. **Metrics follow `docs/metrics.md`.** Shares are total ÷ total; salaries use medians; no share or statistic is shown from fewer than 10 postings (counts are exact and always shown).

## Conventions

- **SQL:** migrations live in `sql/`, including the `mart` views, with every column described. Python runs parameterised queries only.
- **Connectors:** each source has its own connector implementing the base interface. Connectors fetch and land raw data; they contain no business logic.
- **Logs:** JSON, carrying run_id, source and company.
- **Code:** type hints everywhere; docstrings on public functions.
- **Git:** one branch per feature; conventional commit messages; PR descriptions say what was tested.
- **DEVLOG.md:** when we hit a real bug, add an entry with:
  - symptom;
  - cause;
  - fix;
  - how it was found;
  - whether AI-written code was involved.

## End of each step

When a step in PLAN.md's "Steps at a glance" is finished:

1. Tick the step and update the status line in PLAN.md.
2. Give me a short summary in Chinese that I can paste into my planning chat:
   - what was done;
   - any decision that changed;
   - open problems;
   - the next step.

## Definition of done (any task)

- Tests pass locally and in CI.
- Every doc the change affects is updated.
- I can explain the change in two sentences.
