# TechJobRadar

An hourly data pipeline on AWS that tracks tech job postings from the public job-board APIs
companies use (Greenhouse, Lever, Ashby and Workable), keeps each posting's current state in
PostgreSQL, and sends new postings that match my rules to my phone.

I built it for my own job search: company career pages are where postings appear first, and
there are hundreds of them. It is also a project to learn data engineering on AWS, end to end.

## What's real

As of 2026-12-18:

- **457 job boards** tracked, found by a discovery job over 2,331 seed companies
  (`docs/sources.md`), plus the two SimplifyJobs lists; about **46,000 open postings**.
- **Postings on systems it doesn't fetch**, through the SimplifyJobs lists (about 4,400 open):
  Workday (its terms forbid fetching its sites), SmartRecruiters, iCIMS, Oracle and 21
  others. No request goes to those systems. A change in the lists' format fails the fetch
  instead of loading nothing.
- **Runs hourly on AWS** with no laptop involved: fetch, load into RDS, alert.
- **Alerts on Telegram**, each posting at most once, for postings that match my rules.
- **Alarm emails** for crashes, failed boards, suspicious empties, a fetch close to Lambda's
  time limit, and silence (no successful load in 3 hours). A forced failure was tested.
- **A live dashboard** at https://d20wxwtekqqf15.cloudfront.net: the open postings with
  filters, simple market counts, the intern and co-op market of the GTA, Ontario and Canada,
  and each board's health. Its numbers match a hand-written query on RDS.
- 770+ tests, run in CI; every load is idempotent and tested as such.

All ten steps in PLAN.md are done. SmartRecruiters, Recruitee, Breezy, Personio, BambooHR and
JazzHR were checked and are not fetched: their terms, robots.txt or keys don't allow it, or
they hold none of my target companies (`docs/sources.md`). Their postings in the SimplifyJobs
lists, where there are any, come through the lists instead.
The plan and every decision are in [PLAN.md](PLAN.md).

## Architecture

```
            EventBridge Scheduler
     :00 ─────────┘           └───────── :15
      │                                   │
      v                                   v
  Lambda fetch ──> public ATS APIs    Lambda notify ──> Telegram
  (no VPC)                            (no VPC; token from SSM)
      │                                   ^
      │ raw/<run_id>.tar, then            │ outbox/<message>.json
      │ runs/<run_id>.json                │
      v                                   │
   ┌──────────────────── S3 bucket ───────┴───────────────┐
   │ config/  raw/ (7 days)  runs/  outbox/  outbox-sent/ │
   └──────┬───────────────────────────────────────────────┘
          │ S3 event on runs/            ^ S3 gateway endpoint (free)
          v                              │
  ┌─────────────── default VPC, no NAT ──┴───────────┐
  │  Lambda load ──────────────> RDS PostgreSQL 16   │
  │  Lambda migrate (by hand)    (no public access)  │
  └──────────────────────────────────────────────────┘

  CloudWatch Logs ─> metric filters ─> 5 alarms ─> SNS ─> email

  Dashboard: CloudFront ─> S3 (the page) and ─> Lambda api (FastAPI, in the VPC) ─> RDS
```

How it fits together:
- **One container image, four Lambdas** (arm64; `techjobradar/aws/handlers.py`). Each
  handler moves files between S3 and `/tmp` and calls the same code `make` runs locally.
- **No NAT gateway.** RDS needs a VPC, and Telegram needs the internet. Only load and migrate
  run in the VPC; they reach S3 through a free gateway endpoint. fetch and notify run outside
  it.
- **Transactional outbox.** load records each alert in `ops.alerts_sent` and writes its
  message to S3 `outbox/` in one transaction; notify, outside the VPC, delivers it. An alert
  can be sent twice in a rare failure, but never lost (`docs/alerts.md`).
- **Conservative closing.** A posting closes only after two successful runs without it; a
  board that suddenly returns nothing is a *suspicious empty* and closes nothing.
- **Least privilege.** One IAM role per function, scoped to S3 prefixes (`aws/iam/`). Secrets
  live in SSM Parameter Store, never in the repo.

## Run it locally

Needs conda, Docker and make.

```
conda create -n techjobradar python=3.13 && conda activate techjobradar
make setup          # dependencies, .env from .env.example, PostgreSQL in Docker
make db-migrate
cp config/watchlist.example.yaml config/watchlist.yaml   # then add boards
make run            # fetch -> load -> alert
make test
```

`make alert-preview` shows what would be sent without Telegram. Alert setup is in
`docs/alerts.md`; every command is listed in [CLAUDE.md](CLAUDE.md#commands).

## Run it on AWS

`docs/aws-setup.md` rebuilds the whole AWS side from an empty account, with the reason for
every setting. `docs/runbook.md` covers every alarm and the everyday tasks.

- **Deploy:** `make deploy` (image tagged with the git commit).
- **Switch off:** disable the two EventBridge schedules. Nothing is deleted; RDS keeps
  billing until it is stopped or deleted.
- **Cost:** about $16 a month, almost all RDS, paid from AWS Free plan credits
  (PLAN.md §10). A $20 budget sends email alerts.

## Dashboard

Four pages over the current postings (Steps 8 and 9), live at https://d20wxwtekqqf15.cloudfront.net:

- **Jobs**: open postings with filters (Canada, Ontario, remote, intern / co-op, new grad, new
  this week, matching my alerts, keyword), 50 per page. Each links to the original posting;
  descriptions are never shown.
- **Interns**: the intern and co-op market of the GTA, Ontario or Canada: role categories,
  start terms, lengths, hourly pay, every skill asked for by kind, and the employers hiring the
  most interns. Each chart says how many postings it rests on.
- **Market**: open postings, new this week and matching my alerts; who is hiring most; where
  the jobs are; remote or not. Every number is defined in `docs/metrics.md`.
- **Health**: each board's latest fetch, labelled ok, empty, suspicious empty, not found,
  failed or stale, problems first.

```
React (frontend/) ──> FastAPI (techjobradar/api/, read-only) ──> mart views ──> core tables
```

- **Numbers are SQL views** in the `mart` schema (`sql/migrations/0008`–`0011`), so every page
  means the same thing by "open", "new" or "for me". The API reads only those views.
- **Checked against a hand-written query.** `make check-counts` recomputes the Market numbers
  straight from `core.*`, written a second way; the tests run the same queries.
- **Read-only.** The API's database connection refuses writes; filters are a fixed list, and the
  keyword is a query parameter, never SQL.
- **Public mode.** On the public site (`TJR_PUBLIC=1`) the API lists no SimplifyJobs posting
  (their lists have no licence to republish; they still count in the totals) and says nothing
  about my alert rules.

Run it: `make api` in one terminal, `make web` in another, then open http://localhost:5173.
The API documents itself at http://localhost:8000/docs.

## Docs

| File | What |
|---|---|
| [PLAN.md](PLAN.md) | Scope, architecture, decisions, phases |
| [docs/aws-setup.md](docs/aws-setup.md) | Every AWS resource, its settings and why |
| [docs/runbook.md](docs/runbook.md) | What each alarm means and how to fix it |
| [docs/data-dictionary.md](docs/data-dictionary.md) | Every table and column |
| [docs/sources.md](docs/sources.md) | Each ATS API: endpoint, fields, quirks |
| [docs/alerts.md](docs/alerts.md) | Telegram setup, rules, the outbox |
| [docs/metrics.md](docs/metrics.md) | What every dashboard number means, and the rules they follow |
| [DEVLOG.md](DEVLOG.md) | Real bugs: symptom, cause, fix, and whether AI-written code was involved |

## Being a polite client

Only public, documented job-board APIs; at most one request per board per hour; a
User-Agent with a contact address; timeouts, and backoff with jitter on 429 and 5xx. Job
descriptions are stored for analysis only and never republished: alerts show the title,
company and location, and link to the original posting.
