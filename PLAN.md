# TechJobRadar — Project Plan

**Status:** draft v5, November 2026 (Steps 6–9 reworked on 2026-11-30: hourly on AWS first, then Workday, then the dashboard; Redshift, Tableau and dbt move to Stretch). Step 1 done on 2026-11-24. Step 2 done on 2026-11-29: discovery v1 over all 107 seeds found 38 companies with a board, and the 33 boards approved on review are fetched. Step 3 done on 2026-11-29: discovery merges four seed sources (2,053 seeds after merging), found 1,889 boards, and 411 are now tracked (376 approved by rule, 35 by me). Step 4 done on 2026-11-30: the database keeps each posting's current state; the first full run loaded 39,965 open postings from 411 boards, and every board matched its API count. Step 5 done on 2026-11-30: new postings that match `config/alerts.yaml` go to Telegram, each once. The first real alert sent 32 co-op and intern postings in Ontario or remote for Canada, in 2 messages. Steps 6–9 reworked on 2026-11-30 (see Direction below). Interviews are expected in December 2026, so v0.1 (Step 6) comes first. Step 6 built on 2026-12-04: fetch, load and notify run hourly on AWS (S3, RDS, four Lambdas from one image, EventBridge Scheduler, an S3 event), alerts reach my phone from AWS, and four CloudWatch alarms email me; a forced failure fired one. notify runs on a schedule at :15 instead of on each outbox item, because a new account allows only 10 concurrent Lambda executions. Step 6 done on 2026-12-08: 99 hours unattended from 2026-12-04 22:00 UTC, every hourly fetch, load and notify ran, none missing or doubled, no crash; real alerts reached my phone; about $0.52 a day, in line with §10. Two real board changes on the way: Nasdaq's Greenhouse board emptied (a suspicious empty, believed after 24 hours) and exposed noisy alarms, fixed to one email per incident; Hankook Tire America's board returns 404 since 2026-12-06. Step 7 done on 2026-12-08: Workday's terms forbid automated access to its sites (checked 2026-12-04), so its postings come from the SimplifyJobs lists instead (source `simplify`). The first local run loaded 2,565 open Workday postings, matching a count by hand. Deployed on 2026-12-09 01:31 UTC (image `f7ec0b5`, migration 0006 on RDS); the first run on AWS (02:00 UTC) loaded 895 new-grad and 1,667 intern postings, and at 02:15 UTC 34 intern and co-op postings in Ontario or remote for Canada reached my phone in 3 messages. The same upload removed Hankook Tire America's 404 board from the S3 watchlist, which ended the hourly needs-a-look alarm open since 2026-12-06. Step 8 done on 2026-12-18: the dashboard is live at https://d20wxwtekqqf15.cloudfront.net (React on S3 + CloudFront; a read-only FastAPI app as a fifth Lambda in the VPC; six `mart` views define every number, `docs/metrics.md`). The loader now records each board's latest fetch (migration 0007), and the first load with it on AWS (01:00 UTC) ran clean: 408 boards ok, 4 empty, 1 unknown (Hankook Tire America, removed from the watchlist before the status existed), no alarm. Every live Market number matched the hand-written queries run on RDS (`{"check_counts": true}`; 42,266 open postings, 3,783 new this week). The site is public: the API lists no SimplifyJobs posting and hides everything about my alert rules. Step 9 done on 2026-12-18: the Interns page (https://d20wxwtekqqf15.cloudfront.net/#/interns) shows the intern and co-op market of the GTA, Ontario and Canada: 15 role categories, start terms, lengths, hourly CAD pay (median from 10 postings), every skill by 12 kinds, and the employers hiring the most interns. The loader judges the GTA, start term, length, pay and skills at load (migration 0012); the first load with it on AWS (03:00 UTC) ran clean, and every live number matched the hand-written queries run on RDS (GTA: 157 internships, 97 starting Summer 2027; Ontario median $25.75 an hour from 16 postings; the GTA's pay rests on 8, too few to show). The post-deploy check found a real bug, fixed the same night (DEVLOG). Step 10 done on 2026-12-18: Workable is the fourth ATS; SmartRecruiters, Recruitee, Breezy, Personio, BambooHR and JazzHR were checked and left out (robots.txt or the terms don't allow them, they need a key, or they hold none of my target companies; `docs/sources.md`). Only per-source code was added (a connector, a reader, a location branch); the connector base, loader, alerts, API and dashboard didn't change. Workable's public endpoint limits hard and answers 429 with `Retry-After: 0`, which exposed a real bug (DEVLOG): requests to it are now five seconds apart, an ATS that answers 429 is asked nothing more that run, and Workable boards come from links only. Discovery found 246 Workable boards and approved 42 by rule; four are recruiters that post other companies' jobs, now on a new ignore list (`ignored_boards` in `config/discovery.yaml`), so 38 are tracked. Deployed on 2026-12-18 about 18:19 UTC (image `2747099`, migration 0015 on RDS); the first run on AWS (19:00 UTC) fetched 452 boards in 8.6 minutes with no failure and no 429, loaded 1,586 new Workable postings, and at 19:15 UTC one new matching posting reached my phone. Every live Market and Interns number matched the hand-written queries run on RDS (44,400 open postings, 3,841 new this week; GTA 157 internships). A fifth alarm, `tjr-fetch-slow`, warns when a fetch passes 12 of Lambda's 15 minutes. Other systems through SimplifyJobs on 2026-12-18 (decision below): the lists' postings on every job-board system we don't fetch (SmartRecruiters, iCIMS, Oracle, UKG, BambooHR, JazzHR and 18 more) are now loaded like Workday's, with no request to those systems. Deployed about 20:15 UTC (image `7ef9bb9`, migration 0016 on RDS); the first run on AWS (21:00 UTC) loaded 1,877 new postings from the two lists, which now hold 1,579 open new-grad and 2,793 open intern postings, and at 21:15 UTC 25 intern and co-op postings in Ontario reached my phone in 2 messages, 24 of them from the newly loaded systems. Every live Market and Interns number matched the hand-written queries run on RDS (46,240 open postings, up from 44,377; GTA 208 internships, up from 158). The same check found a real bug (DEVLOG): discovery had silently dropped six approved boards whose companies SimplifyJobs removed from its lists, and a failed probe could drop a board the same way. Discovery now reads `config/watchlist.auto.yaml` back as a seed source and keeps a seed's last complete probe when a request fails; the six boards are back, and 422 boards are approved by rule. After the upload, the 22:00 UTC run fetched 459 boards with no failure, and Health shows no stale board. SuccessFactors career sites through SimplifyJobs on 2026-12-20 (decision below): job pages on a company's own domain, such as jobs.scotiabank.com, are now recognised by their path and loaded from the lists. Deployed at 05:10 UTC (image `3b0273c`, no migration); after the first run on AWS (06:00 UTC), Health showed 460 boards ok, 4 empty and none failed or stale, and the two lists' open postings rose by 220, as the local comparison predicted (intern 2,771 to 2,939, new-grad 1,567 to 1,619). At 06:15 UTC 8 intern and co-op postings in Ontario reached my phone in 1 message, all from the newly loaded sites (Celestica 4, Scotiabank 2, L3Harris 2); every alarm stayed OK. Next: every step is done and the pipeline runs hourly; Phase 5 items only if time, my choice which. Update this file whenever a decision changes.

## What TechJobRadar is

TechJobRadar is a personal job-market data platform. Every hour, on AWS, it pulls open postings from the public job-board APIs of a watchlist of companies, standardizes them into one schema, and keeps each posting's current state: open or closed, and when it was first and last seen. It alerts me within the hour when a new posting matches what I'm looking for. A dashboard shows the postings open right now, with simple counts by company, location and workplace type.

## Why it exists

- **I use it myself.** I'm looking for data engineering and backend internships in Toronto.
- **The data is real.** Every posting comes from official public APIs, not simulated data.
- **It runs on its own.** Alerts are only useful if they arrive within the hour, laptop on or off, so the pipeline runs hourly on AWS. It runs until my interviews at least, and I switch it off when I choose.

## Steps at a glance

| Step | Goal | Done when | Phase in this plan |
|---|---|---|---|
| 1 ✅ | Set up: repo, Docker PostgreSQL, CI, Claude Code | The code connects to the local database and CI is green | Phase 0 |
| 2 ✅ | Fetch: discovery v1 finds the ATS boards for my ~20 seed companies; pull their postings from Greenhouse, Lever and Ashby; save the raw responses | One manual run shows real postings from every company with a supported board | Phases 0–1 |
| 3 ✅ | Grow the pool: one bulk discovery run over my ~100-name Canada list, the SimplifyJobs GitHub lists, the yc-oss directory and links found by search, with auto-approval rules | A few hundred candidates found; the approved ones are tracked | Phase 1 |
| 4 ✅ | Remember: load into PostgreSQL, compare with the last run, keep each posting's current state and mark it open or closed (no history) | Two runs in a row change nothing; a posting closes only after two misses | Phase 1 |
| 5 ✅ | Alert: send new matching postings to my phone | I receive the first real alert | Phase 1 |
| 6 ✅ | Run hourly on AWS: S3, RDS, three Lambdas, EventBridge Scheduler, CloudWatch alarms, README and runbook. This is v0.1, the version I apply with | It runs for three days with my laptop off, and a real alert reaches my phone | Phase 2 |
| 7 ✅ | Workday: load the Workday postings that the SimplifyJobs lists carry (Workday's terms forbid fetching its sites directly) | Their postings reach the database and the alerts; a change in the lists' format fails loudly | Phase 3 |
| 8 ✅ | Dashboard: React + FastAPI reading RDS, deployed on AWS, with three pages (Jobs, Market, Health) and simple counts | The live site shows current postings, and its counts match a hand-written query | Phase 3 |
| 9 ✅ | Intern market: the intern and co-op market of the GTA, Ontario and Canada on an Interns page: role, start term, length, hourly pay, skills, top employers | The live Interns page's numbers match a hand-written query on RDS | Phase 3b |
| 10 ✅ | More sources: Workable (SmartRecruiters and others checked and left out, `docs/sources.md`) | Each new source is added without changing core code | Phase 4 |

**Workday moves up (decided 2026-11-29).** The rule was: if Step 3 shows many of my target companies on Workday, fetch Workday right after the AWS step. It did. Among the target companies Step 2 couldn't find and whose system is known, Workday is the most common (15 of 34, mostly banks, insurers, pension funds and large tech companies), and in the SimplifyJobs lists Workday carries 3–5 times as many Canadian postings as Greenhouse, Lever and Ashby together. So Workday is Step 7, right after Step 6.

**Workday through SimplifyJobs, not its sites (decided 2026-12-04).** Step 7 began with the terms check. Workday's Online Terms of Service (last updated 2026-08-13) forbid "data mining, robots or similar data gathering or extraction methods", "applications that interact with our Sites without our prior written consent" and ignoring its robots.txt. There is no official job API: the career sites call an undocumented internal endpoint, and TD's site answered even a robots.txt request with HTTP 429 "Security Check". So TechJobRadar sends no request to Workday. Instead it reads the Workday postings in the SimplifyJobs lists it already downloads for discovery (on 2026-12-04: 894 active new-grad and 1,750 active intern postings on Workday, 199 of them in Canada or remote). The trade-off: only roles SimplifyJobs lists, mostly new grad and intern (the job-search target), and they can appear hours or days late. Details in `docs/sources.md`.

**Other systems through SimplifyJobs (decided 2026-12-18).** Step 10 left SmartRecruiters, BambooHR, JazzHR and others unfetched, but the SimplifyJobs lists carry their postings as they carry Workday's. So the `simplify` source now keeps every posting whose link is on a job-board system we recognise but don't fetch directly: SmartRecruiters, iCIMS, Oracle, UKG, BambooHR, JazzHR and 18 more, and the regional Greenhouse and Lever instances (the tables in `discovery/links.py`). No request goes to those systems. On 2026-12-18 this added 1,839 open postings, 162 of them in Canada, and 23 would alert; SmartRecruiters alone would have added 172, 3 in Canada, none alerting. The rule is one condition, "a system we know, not fetched directly" (`not link.supported`), so each posting comes from one place: a board fetched directly, or a list. Links to a company's own site (amazon.jobs, stripe.com; 1,941 open postings) stay out: such a site may front a board we already fetch, as stripe.com fronts Stripe's Greenhouse board, and its postings would be loaded twice. One kind is a system we know after all (added 2026-12-20, same rule): SuccessFactors career sites run on the company's own domain (jobs.scotiabank.com, careers.celestica.com), but every job page has the path `/job/<title>/<numeric id>/`, so `links.py` recognises them by path. Such a page is SuccessFactors' own and can't front a board we fetch. On the 2026-12-19 lists this added 220 open postings, 24 of them in Canada, and 8 would alert. The trade-off is Workday's: only roles SimplifyJobs lists, sometimes late. Details in `docs/sources.md`.

**Direction (decided 2026-11-30).**
- The goal is hourly alerts plus a dashboard of the postings open right now.
- It runs hourly on AWS, laptop on or off, until my interviews at least (expected December 2026). I switch it off when I choose. The schedule can be paused without deleting anything.
- The database keeps only each posting's current state, with no history.
- Market analysis is secondary and stays very simple: counts computed from the current postings (§4.1).
- Order: AWS first (it makes alerts hourly and is the experience the co-op asks for), then Workday, then the dashboard, which reads the database on AWS from day one.
- Redshift, Tableau, ODBC, dbt and Step Functions move to Stretch. The data is about 40,000 rows and the analysis is simple counts, so PostgreSQL is enough; a warehouse would add cost and a second copy of the data for no new answer.
- Cost: about $15 a month, mostly RDS (§10). A new AWS account's Free plan credits should cover the first months.

**Every step follows the same loop:** new Claude Code conversation → plan mode → I approve → build and test → commit → summary for me.

---

## 1. Sources

| Phase | Source | Access | Notes |
|---|---|---|---|
| 1 | Greenhouse Job Board API | Public, no key | `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true`. Add `&pay_transparency=true` for pay ranges: it works on the list endpoint too, although the docs mention it only for single jobs (checked 2026-11-29, see `docs/sources.md`). |
| 1 | Lever Postings API | Public, no key | `GET https://api.lever.co/v0/postings/{company}?mode=json`. Sites on Lever's EU instance (`api.eu.lever.co`) are out of scope, since the target market is Canada. |
| 1 | Ashby Job Postings API | Public, no key | `GET https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=true` |
| 4 | SmartRecruiters Posting API | **Not used** (decided 2026-12-17) | `api.smartrecruiters.com/robots.txt` allows only LinkedIn's crawler, and the docs present the API as a tool for customers' own career sites. As with Workday, robots.txt counts as part of the terms (hard rule 5). Recruitee, Breezy, Personio, BambooHR and JazzHR were checked too and left out: `docs/sources.md`, "Job-board APIs looked at, not used". Their postings in the SimplifyJobs lists are loaded through row 3 since 2026-12-18, with no request to them. |
| 4 | Workable widget API | Public, no key | `GET https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true` (the documented `www.workable.com/api/accounts/{subdomain}` redirects there). Descriptions included, no pay. A job open in several places is listed once per place; the connector joins them (`docs/sources.md`). |
| 1 | YC companies via the yc-oss directory | Public JSON copy of the YC company directory | A seed for the discovery job (§1.1): find YC companies that are hiring, then poll their own ATS board. Work at a Startup itself has no official API; don't scrape it. |
| 5 | Adzuna API | Free developer key | Aggregator with broader coverage (larger employers); requires cross-source dedup |
| 3 | Workday postings, through the SimplifyJobs lists | Public JSON file on GitHub (`listings.json`), no key | Workday's terms forbid automated access to its sites and it has no official API (checked 2026-12-04, see `docs/sources.md`), so no request goes to Workday. The lists' Workday postings are loaded as source `simplify`, one board per list; since 2026-12-18, so are their postings on every other system we recognise but don't fetch, such as SmartRecruiters and iCIMS ("Other systems through SimplifyJobs"). The lists have no licence: use the facts for my own search and never republish the list. |

**Phase 0:** verify every endpoint and parameter against current docs before writing code that depends on it.

**Being a good citizen:**
- Poll hourly at most.
- Call list endpoints every hour, and fetch a posting's detail only when it is new or changed (§4).
- Send a User-Agent that names the project and gives a contact email.
- Back off on 429 and 5xx responses.
- Never republish full job descriptions. The dashboard shows title, company, location, workplace type, and a link to the original posting.

### 1.1 Finding companies: the discovery job

The watchlist should grow to a few hundred companies quickly, without copying lists by hand. One bulk run bootstraps the pool; after that, discovery runs on my laptop when I add seeds, at most once a day, and processes only new or changed seeds. It stays local (decided 2026-11-30): new companies come from new seeds, not from running more often. Step 6 uploads the watchlists to S3 for the hourly fetch. Candidates that pass the auto-approval rules are tracked right away; the rest wait for my review. This is the "connect potential new partners" task in miniature.

**Seeds,** highest priority first (details in `docs/sources.md`):
- My own curated Canada list: about 100 company names in `config/seeds.yaml`. Step 3 decided against looking up a careers page for every name: the other sources are links already. Of the 69 names Step 2 couldn't find, 5 turned up under other tokens through the other sources, 15 use Workday, 13 use other systems, and 35 are unknown.
- Links found by searching each ATS's job-board domain for Canadian places (for example Ashby + "Toronto"), kept by hand in `config/seed_links.txt`.
- The SimplifyJobs new-grad and internship lists on GitHub (`simplify_lists` in `config/discovery.yaml`). Every posting's link names a board, open or closed.
- The yc-oss directory, filtered to the Canada region (`yc_oss`). It has names only, so its boards are guessed.
- The boards approved by rule already (`config/watchlist.auto.yaml`), so a board stays tracked while it passes the rules, even once no other source names it (decided 2026-12-18): SimplifyJobs removes companies from its lists, and six approved boards with postings in Canada had dropped silently that way (DEVLOG).

When several sources name the same board, or the same company for name-only seeds, it is probed once, under the name of the highest source. Boards already in the watchlist are not probed.

**Steps:**
1. Extract (company, ATS, token) from any link that matches a known pattern: `boards.greenhouse.io/{token}`, `job-boards.greenhouse.io/{token}`, `jobs.lever.co/{slug}`, `jobs.ashbyhq.com/{name}`, `apply.workable.com/{subdomain}`. Links to systems we don't fetch (Workday's `*.myworkdayjobs.com`, Lever's EU `jobs.eu.lever.co`, SmartRecruiters, iCIMS, Oracle and others: the tables in `discovery/links.py`) are reported as unsupported, not probed.
2. For seeds that are only a name, generate a few candidate tokens (lowercase, no spaces, hyphenated) and probe each ATS except Workable, whose boards come only from links: guessed names there mostly found empty accounts, and its rate limit is tight (decided 2026-12-18).
3. Decide whether a board exists using rules that differ per ATS. In Phase 0, record what each ATS returns for a board that doesn't exist. All four ATSs in use return 404. (SmartRecruiters returns `totalFound: 0` instead, so it would have needed a second signal; it isn't used.)
4. Write the results to a candidates file in `data/discovery/`, one pasteable line per board with review hints. (The files are the record. A `core.company_candidates` table is added only if a later step needs one.)
5. Apply the auto-approval rules in `config/discovery.yaml`. A board is approved automatically when it has at least `min_canada_postings` (1) postings in Canada or remote for Canada **and** its token was read from a link, not guessed from a name (`allow_guessed_tokens: false`), because a guessed token can belong to another company with the same name, **and** it isn't on the ignore list (`ignored_boards`, below). Approved boards are written to `config/watchlist.auto.yaml` (gitignored, written again on every run; a board stays there while it passes the rules), which `make fetch` reads together with `config/watchlist.yaml`. A board leaves it only when a complete probe finds it no longer passes (no postings in Canada, or the board is gone), when it is put on the ignore list, or when it moves to `config/watchlist.yaml`. The candidates file sorts every board into `auto_approved`, `needs_review`, `no_canada_jobs`, `already_watched` or `ignored`; I approve a board under review by copying its line into `config/watchlist.yaml`. Nothing is rejected automatically.

**Politeness:** probe slowly: at most one request per second per ATS, and one every five seconds on Workable, whose limit is tighter. An ATS that answers 429 is asked nothing more in that run; the next run probes the seeds it skipped. Probes take turns between the ATSs, so the bulk run over about 2,000 seeds (three ATSs then) took 29 minutes. Each probe is saved as soon as it ends (`data/discovery/probed.jsonl`), so a stopped run resumes where it stopped, and later runs probe only seeds that are new, failed last time, were last probed more than 30 days ago, or were probed by name before an ATS that names are tried on was added (such a probe never looked there; Workable isn't one). A probe in which a request failed changes no verdict: until the seed is probed again, its last complete probe stands, so a failed check drops no board (as a failed fetch closes no posting). This matters because the bulk run's probes all fall due on the same day, 30 days later. Running discovery more often doesn't find more companies; new seeds do.

**Dropping a board that passes the rules:** list it under `ignored_boards` in `config/discovery.yaml`, with the reason. Discovery then never approves it automatically: it is still probed, and the candidates file lists it under `ignored`. A board in `config/watchlist.yaml` is fetched either way, since the watchlist is my own choice. The first entries (2026-12-18) are four Workable recruiters that post other companies' jobs, hundreds at a time: Weekday AI, Fuku, Raydar and HireHawk. Commenting out a board's line in `seed_links.txt` doesn't drop it once it is approved, since `config/watchlist.auto.yaml` names it too; the ignore list does. Postings already loaded from a dropped board stay open; the Health page shows the board as stale.

---

## 2. Architecture

```
EventBridge Scheduler (hourly; pause it to switch TechJobRadar off)
        |
        v
Lambda "fetch" (no VPC) ---> each tracked board's public API
        |  raw JSON, one gzip file per company per run   (watchlists read from S3 config/)
        v
S3 raw/ ------(S3 event)------> Lambda "load" (in VPC; S3 via gateway endpoint)
                                parse -> standardize -> upsert -> close missing
                                        |
                                        v
                                RDS PostgreSQL
                                schemas: core / mart / ops
                                        |
                                        |  new jobs matching my alert rules
                                        v
                                recorded in ops.alerts_sent + S3 outbox/ -> Lambda "notify" -> Telegram

Step 8:  React (S3 + CloudFront) -> FastAPI -> RDS (core, mart views)
Always:  CloudWatch Logs -> metric filters -> alarms -> SNS email
Laptop:  discovery (when I add seeds) -> upload watchlists to S3 config/
```

**Local first.** The same code runs on a laptop with Docker PostgreSQL before anything moves to AWS, and the laptop stays where code is written and tested.

**Open for Step 6's plan.** Both are checked against the AWS docs before building:
- ~~"notify" needs both the database and the internet.~~ Solved by the outbox (decision 5): "load" queues to S3, "notify" delivers without the database.
- ~~"notify" runs on each new `outbox/` item, with reserved concurrency 1.~~ A new account allows only 10 concurrent Lambda executions and none can be reserved, so "notify" runs only on a schedule, at 15 minutes past each hour, after fetch (about 6 minutes) and load (about 20 seconds). One schedule means one delivery at a time, and a failed message is retried the next hour (decided 2026-12-04).
- A full fetch of 411 boards must fit in Lambda's 15-minute limit; if it doesn't, split the run by source.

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
- The raw files are the only history: kept locally, and in S3 for 7 days from Step 6 (enough to debug or reload a recent run, and about 9 GB).
- Storing only the current state is small: 39,965 postings take 23 MB.

**4. Three Lambdas, with S3 as the bridge.**
A Lambda inside a VPC can't reach the internet or most AWS APIs without a NAT gateway, which is billed by the hour.
- "fetch" (calls the job boards) and "notify" (sends alerts) run outside the VPC.
- "load" (writes to RDS) runs inside the VPC.
- S3 connects them through a free gateway endpoint and S3 events.

**5. Alerts are idempotent, through a transactional outbox (Step 5; outbox in Step 6, `docs/alerts.md`).**
- Each posting is alerted at most once per channel. `ops.alerts_sent` records every alert, and its primary key (job_id, channel) refuses a second one.
- Step 5 sent each message inside its transaction. On AWS that needs one Lambda with both the database and the internet, so Step 6 splits it in two (decided 2026-12-02):
  - **queue** ("load", in the VPC): one transaction inserts the rows, puts the messages in the outbox (S3 `outbox/`; `data/outbox/` locally), then commits.
  - **deliver** ("notify", outside the VPC): sends each pending message oldest first, and marks it sent only after Telegram accepted it. A failed one stays pending for the next delivery.
  - A second run at the same moment fails on the primary key before it puts anything.
  - Rejected: IPv6 egress from the VPC, because not every job board may answer over IPv6.
- Exactly once isn't possible with an outside service. Every failure (a lost answer, a failed mark-sent, a failed COMMIT after the put) ends in a duplicate, never a lost alert. A rare duplicate is the smaller harm.
- `sent_at` means queued, not accepted (migration 0005).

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
- `mart` views for the dashboard's counts (Step 8).
- `ops.ingestion_runs`, only if the Health page or an alarm needs more than the JSON logs and `core.companies` give. For now the raw files and JSON logs record every fetch and load.
- Not planned: `ops.dq_results`, `core.company_candidates`, a skills dictionary.

---

## 4. Pipeline rules

- **Run status per company.** Every fetch records success, empty or failed, in the raw file and the JSON log.
- **List first, details on demand.** Every hour, call only the list endpoints. Fetch a posting's detail (full description) only when it is new or its list-level fields changed. Greenhouse, Lever, Ashby and Workable already return descriptions (and pay, except Workable) in the list response, so they need one request per board per run.
- **Closing rule.** A posting is closed only after it is missing from two consecutive *successful* runs of that company. A failed or not_found run never closes anything, and doesn't count. `core.jobs.missed_runs` counts the misses; seeing the posting again resets it.
- **Suspicious empty.** If a company had five or more open postings and suddenly returns zero:
  - the load logs a warning, reports "Needs a look", exits with 1, and closes nothing;
  - if the board is still empty 24 hours after the first empty response, the empty is believed, and its postings start counting misses (decided 2026-11-30). With hourly runs, that is about 24 runs in a row that came back empty.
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
- **Salary, skills, start term, length and role, for internships (Step 9, decided 2026-12-18; Stretch before).** Judged at load from the raw job, like the location facts, since descriptions aren't stored (`techjobradar/normalize/`):
  - Pay uses the structured compensation fields only (Greenhouse, Lever, Ashby; Workable has none), in whole units with its period; a range that doesn't fit its period is dropped, not guessed. The Interns page converts CAD ranges to hourly under a stated assumption (40 hours a week, 2,080 a year).
  - Skills use a word-boundary dictionary of 66 skills in 12 categories; precision on a hand-checked sample of 40 matches was 40/40. Descriptions, and so skills, start terms and lengths, are read only for internship titles: it means nothing for full-time jobs and made each load 20 seconds slower.
  - The role category is read from the title in the `mart` views, so a rule change needs no reload.
- **Alert rules (`config/alerts.yaml`, built in Step 5; see `docs/alerts.md`).**
  - A posting is sent when all four hold:
    - its title contains one of `roles`;
    - it contains one of `levels`, if any are listed;
    - it contains none of `exclude`;
    - one of the `places` switched on fits it (canada, ontario, remote_canada, remote_anywhere).
  - For now (decided 2026-11-30): co-op and intern tech roles in Ontario or remote for Canada, and no remote roles outside Canada. That matched 32 open postings.
  - "New" means not sent yet. The first run sends every posting that matches today, and a rule change sends the postings that start matching.
- **Resilience.** Timeouts on every request; exponential backoff with jitter; a per-source concurrency limit. A failing source is marked failed for the run and never blocks the others.
- **Reconciliation.** After each load, the open postings stored as seen in a run must equal the valid postings the API returned. Postings missed once stay open, so they are not counted. Checked by hand on 2026-11-30: all 411 boards matched. Automated in Step 6: a mismatch is logged and raises an alarm.
- **Data-quality rules** (Step 6 keeps only these):
  - Required fields are present (already enforced: rows without them are logged with the reason).
  - No duplicate (source, source_job_id) (already enforced by a unique key).
  - Freshness: a successful run within the last 3 hours, or an alarm fires.

### 4.1 Market analytics

**Simple counts from the current postings only (decided 2026-11-30).** Built in Step 8 as plain SQL views in the `mart` schema, shown on the dashboard's Market page:

| Question | Metric |
|---|---|
| Who is hiring most? | Open postings by company, top 20 |
| Where are the jobs? | Open postings in Ontario, in the rest of Canada, remote for Canada, and outside Canada (`in_canada`, `in_ontario`, `remote`) |
| Remote or not? | Open postings by workplace type: remote, hybrid, onsite, not stated |
| What's new? | Open postings first seen in the last 7 days, not counting each board's first load |
| What's open for me? | Open postings that match my alert rules (those alerted, in `ops.alerts_sent`), and how many are new this week |

Trends and time-to-close are not built: they need history. Skills, pay, start terms, lengths and role categories are built for internships in Step 9 (§4.2); for full-time jobs they wait.

**Metric rules** (written out in `docs/metrics.md`):
- Shares are total numerator ÷ total denominator, never an average of per-group rates.
- A share is shown only when it rests on at least 10 postings; otherwise "not enough data". Counts are exact and always shown (decided 2026-12-17: hiding "3 new for me" would hide facts, not noise).
- "New this week" means first seen in the last 7 days and later than the board's first load (decided 2026-12-17): a board's first load brings its whole backlog, which would otherwise count as new for a week, and RDS started on 2026-12-04.
- Applicant counts aren't available from public job-board APIs, so they are not tracked.

### 4.2 The intern market (Step 9)

The Interns page answers, for intern and co-op postings in the GTA, Ontario or Canada:

| Question | Metric |
|---|---|
| How many, and what's new? | Open internships; new this week |
| What kind of role? | Open internships per role category (15) |
| When, and for how long? | Per start term ("Summer 2027"); per length (4, 8, 12, 16 months) |
| What does it pay? | Median and quartiles of hourly pay in CAD, from 10 postings with a CAD range |
| Which skills? | Share of postings with a description naming each skill, and each of 12 skill categories |
| Who hires most interns? | Open internships per employer, top 15 |

Every chart states how many postings it rests on: lengths and pay are stated by few postings, and SimplifyJobs postings have no description, so no skills. Headcount ("how many interns") isn't published by public board APIs; postings are counted instead. Definitions and limits are in `docs/metrics.md`.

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

### Phase 2 — AWS, then v0.1 (Step 6, Dec 1–7)

**Build:**
- A new AWS account on the Free plan, then an AWS Budgets alert before any other resource. Check first that the Free plan covers every service below.
- Region `ca-central-1` (decided 2026-11-30): about $1 a month more than `us-east-1` for RDS, and the data stays in Canada.
- Sign-in: root is used only for billing settings, with MFA. Daily work uses the IAM user with MFA, and the CLI signs in with `aws login` (temporary credentials, no long-lived access keys). Done on 2026-11-30, together with a $20 monthly budget.
- S3 (`raw/` with a 7-day lifecycle rule; `config/` for the watchlists and alert rules).
- Four Lambdas from one arm64 container image (fetch, load, notify, migrate; `techjobradar/aws/handlers.py`, built 2026-12-02). "migrate" is invoked by hand: RDS isn't reachable from the laptop.
- Alerts go through a transactional outbox (§2 decision 5): "load" queues to S3 `outbox/`, "notify" delivers. "notify" runs hourly at :15, so two deliveries never run at once (§2).
- EventBridge Scheduler: fetch hourly, notify at 15 minutes past each hour. Pausing the schedule switches TechJobRadar off without deleting anything.
- RDS PostgreSQL: the smallest instance, single-AZ, not publicly accessible.
- `make upload-config` uploads the watchlists and alert rules from my laptop to S3; `make deploy` pushes the image to ECR and updates the functions; `make lambda-try` runs the image locally.
- SSM Parameter Store for the "notify" Lambda's secrets; encrypted environment variables (or RDS IAM auth) for "load", since SSM isn't reachable from inside the VPC without paid endpoints.
- CloudWatch metric filters and alarms → SNS email: crashes, runs that need a look, suspicious empties, and no successful load in 3 hours. A reconciliation alarm waits until something computes the count (decide after the 3-day run).
- Docs: README (architecture, what's real, how to switch it off), `docs/runbook.md`, `docs/data-dictionary.md`.

**Learn:** AWS accounts and billing, IAM roles and least privilege, Lambda packaging, VPC basics (and why this design avoids NAT), S3 events, EventBridge, CloudWatch alarms. Each AWS piece is built in a small step and explained before the next.

**Done when:**
- It runs unattended for three days with my laptop off.
- A real alert reaches my phone from AWS.
- A forced failure triggers an alarm email.
- The runbook covers every alarm.
- The Budgets alert is set, and the month's forecast matches §10.

### Phase 3 — Workday and the dashboard (Steps 7–8, Dec 8–20)

**Build (Step 7, Workday):**
- Check Workday's terms and how its career sites answer before writing code. If the terms forbid automated access, stop and tell me. (Done 2026-12-04: they do. See "Workday through SimplifyJobs" above.)
- A `simplify` connector behind the same base interface: one board per SimplifyJobs list, keeping its active Workday postings. Each posting keeps its own employer in `core.jobs.company_name`. Hourly is fine: the file is on GitHub, not Workday.
- A change in the lists' format fails loudly instead of silently loading nothing: a missing field fails the fetch (exit 1, alarm `tjr-run-needs-a-look`), and a list that suddenly has no Workday postings is a suspicious empty.
- Built and tested locally; deployed after the Step 6 check and PR #6 (on 2026-12-09, see the status line).

**Build (Step 8, dashboard):**
- A rough Figma wireframe for each page, so the README can show the design next to the page.
- Three pages in React + Vite:
  - Jobs: open postings with filters (Canada, Ontario, remote, intern / co-op, new grad, new this week, keyword) and a link to the original posting;
  - Market: the simple counts in §4.1;
  - Health: each board's latest run, failed boards and suspicious empties.
- FastAPI serving read-only JSON from RDS through psycopg (no ORM: a few read-only queries don't need one).
- The `mart` views for the Market page, as a migration in `sql/`.
- Deployment: React on S3 + CloudFront; FastAPI as a Lambda in the VPC. Check the cost before choosing.
- The page shows only title, company, location, workplace type and a link (hard rule 6).
- **The site is public (decided 2026-12-17)**, and may be opened to others later. With `TJR_PUBLIC=1` the API itself leaves out what mustn't be public: it lists no SimplifyJobs posting (the lists have no licence; their postings still count in the Market totals), and it hides everything about my alert rules ("for me"), which would show what I'm looking for. The board list on the Health page stays visible. Locally, everything shows.

**Learn:** web APIs and FastAPI, React components and data fetching, SQL views, static hosting and CDNs.

**Done when:**
- Workday postings reach the database and the alerts.
- The live site shows current postings, and its counts match a hand-written query.

### Phase 3b — The intern market (Step 9, Dec 18–)

Asked for on 2026-12-18: the dashboard's "where are the jobs" counts don't help choose an internship. For intern and co-op postings in three nesting areas (the GTA, Ontario, Canada):

**Build:**
- An `in_gta` fact at load (Toronto and the regions of Durham, York, Peel and Halton; Waterloo and Hamilton count in Ontario only); a GTA place is in Ontario and Canada too.
- Start term (SimplifyJobs' `terms`, else the title, else the description), length, structured pay and skills, at load, for internships (§4).
- 15 role categories from the title (backend, frontend, full stack, mobile, data engineering, data science, machine learning, analysis, quant, hardware...), in `mart.open_jobs`.
- `mart.intern_*` views by area: counts, roles, terms, lengths, top employers, hourly pay (median and quartiles from 10 postings), skills and skill categories (`docs/metrics.md`).
- `GET /api/interns`, a GTA filter and a "Starts" column on the Jobs page, and an Interns page.

**Done when:** the live Interns page's numbers match the hand-written intern queries run on RDS.

### Phase 4 — More sources (Step 10)

**Build:** Workable, onboarded with `docs/adding-a-source.md` and the `add-source` skill. SmartRecruiters, Recruitee, Breezy, Personio, BambooHR and JazzHR were checked first and left out (decided 2026-12-17, `docs/sources.md`): robots.txt or the terms don't allow them, they need a key, or they hold none of my target companies.

**Done when:** Workable was added without changing the connector base, the loader, alerts, the API or the dashboard (only per-source code: a connector, a reader and a location branch), and its postings reach the alerts, Market and Interns pages.

### Phase 5 — Stretch (only if time)

- Redshift and Tableau, for the co-op's stack: load a snapshot of the current postings into Redshift Serverless with `COPY`, and build one Tableau dashboard over ODBC. Use the $300 trial, check whether a Free plan account can use it, and delete the workgroup when done.
- dbt for the `mart` views, once there are more than a few.
- Skills, salary, seniority and role categories for full-time jobs (Step 9 built them for internships).
- Adzuna, with cross-source dedup (the same role found via the aggregator and via the company's own board).
- Infrastructure as code (Terraform or AWS SAM) for everything built by hand in Steps 6 and 8.
- Airflow running locally in Docker, to learn the most widely used orchestrator.
- A PySpark version of one count, run locally, to compare with the SQL version.

---

## 6. How this maps to the co-op's Phase 2 work (private: remove before the repo goes public)

| Their requirement or deliverable | Where it shows up here |
|---|---|
| Connect new partners | Each ATS is a partner; Workable is a real onboarding, and SmartRecruiters a real decision not to onboard (robots.txt); the discovery job finds new companies to connect |
| Standardize transformation logic across partner APIs | One job schema from three or more different JSON shapes |
| Reusable modules for onboarding | Connector base class, `adding-a-source.md`, `add-source` Claude Code skill |
| Onboard partners without APIs | YC via directory discovery; Workday (Step 7) |
| Daily monitoring, error handling, alerts | Hourly runs on AWS, suspicious-empty detection, CloudWatch alarms, runbook (Step 6) |
| Data-quality checks | Required fields, unique keys, freshness, and reconciliation every run |
| SQL optimization | Indexes for the dashboard's queries, with EXPLAIN ANALYZE before and after (Step 8, if a query is slow) |
| Dashboards validated against source | Health page; stored open count = API count |
| Documentation | Runbook, data dictionary, metric definitions, source docs, ADRs |
| Ingestion into Redshift; Redshift table design | Stretch only: a snapshot loaded with `COPY` |
| Connect to external databases over ODBC | Stretch only: Tableau over the Redshift ODBC driver |
| Update Tableau dashboards with new KPIs | Stretch only: one Tableau dashboard |
| Translate design mockups into working code | Step 8: Figma wireframes → React, shown side by side in the README |
| Write and deploy web applications; React calling a backend API | Step 8: React + FastAPI on AWS with a live URL |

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
│   └── watchlist.auto.yaml      # boards approved by rule; written by discovery, gitignored
├── techjobradar/
│   ├── connectors/              # greenhouse.py, lever.py, ashby.py, workable.py, simplify.py, base.py
│   ├── discovery/               # seed sources, merging, token probing, approval, candidates
│   ├── normalize/               # location (the Canada check)
│   ├── load/                    # load raw files into current state; closing rule
│   ├── quality/                 # reconciliation and freshness checks
│   ├── alerts/                  # rules (matching), telegram (messages), notify (send once)
│   ├── api/                     # FastAPI: read-only JSON over the mart views (Step 8)
│   ├── ops/                     # runs, logging
│   └── cli.py
├── sql/                         # numbered migrations, including the mart views (Step 8)
├── design/                      # Figma wireframe exports (Step 8)
├── aws/                         # Dockerfile, deploy and local-try scripts (Step 6); handlers in techjobradar/aws/
├── frontend/                    # React + Vite dashboard (Step 8); the API is techjobradar/api/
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
- Learning mode for the diff and closing logic, and for each new AWS service in Step 6.
- **Skill:** `.claude/skills/add-source/`
- **Subagent:** `.claude/agents/data-reviewer.md`, which checks for silent row loss, missing tests, and unsafe closing logic.
- **Hooks:** ruff after Python edits (`.claude/hooks/ruff-check.sh`). pytest runs at the end of each small step instead, because it is slow and needs the database. Permission rules block reading and editing `.env`; the personal config files stay readable, by decision.

---

## 10. Cost guardrails

- Create the Budgets alert before any other resource.
- No NAT gateway.
- S3 lifecycle rules on `raw/`.
- One small single-AZ RDS instance.

**Expected monthly cost** (ca-central-1 on-demand prices from the AWS Price List API, checked 2026-11-30; usage from the 2026-11-30 runs: about 51 MB of raw data and 350 KB of logs per hourly run, and a 6-minute fetch):

| Item | Price | Per month |
|---|---|---|
| RDS PostgreSQL db.t4g.micro, Single-AZ, always on | $0.018 per hour | $13.14 |
| RDS gp3 storage, 20 GB | $0.127 per GB-month | $2.54 |
| S3: raw files kept 7 days (about 9 GB), about 2,200 PUTs | $0.025 per GB-month; $0.0055 per 1,000 PUTs | about $0.25 |
| Lambda arm64: about 150,000 GB-seconds and 3,000 requests | free up to 400,000 GB-seconds and 1 million requests | $0 |
| CloudWatch Logs: about 0.25 GB; 4 alarms | free up to 5 GB and 10 alarms ($0.55 per GB, $0.10 per alarm after) | $0 |
| ECR: one image of about 300 MB | free up to 500 MB in the first year, then $0.10 per GB-month | $0 |
| S3 gateway endpoint; no NAT, no public IPv4 | gateway endpoints are free; a public IPv4 would be $0.005 per hour | $0 |
| Dashboard hosting (Step 8): S3 + CloudFront, FastAPI on Lambda | to check in Step 8 | about $0–1 |
| **Total** | | **about $16** |

T4g instances run in Unlimited mode: if the database's average CPU stays above its baseline, CPU credits cost $0.075 per vCPU-hour. The load uses the CPU for seconds per hour, so this should stay at $0; the CPUCreditBalance metric shows it.

**Free plan (checked 2026-11-30 in the AWS Free Tier FAQ and billing docs).**
- A new account gets $100 in credits, plus up to $100 more for activities in the console's "Explore AWS" widget (filter "Earn AWS credits"). The activities must be done within 6 months, and their credits expire 12 months after the account was created. Nothing is charged unless the account upgrades to the Paid plan.
- The plan ends after 6 months or when the credits run out, whichever comes first. This account was created on 2026-11-30, so it ends by 2027-05-30 at the latest.
- At about $16 a month, $100 lasts about 6 months, which leaves almost no margin. **Earn the extra $100 early.** The Billing "Credits" page shows what's left.
- When the plan ends without an upgrade, AWS suspends the account: resources stop and the data can't be reached. AWS keeps the data for 90 days, then permanently deletes the account and everything in it. Upgrading within the 90 days restores access.
- So before 2027-05-30, decide: upgrade to the Paid plan (about $16 a month from then on), or export what I want to keep and let it end. Set a calendar reminder for 2027-05-01.
- RDS and S3 are listed as available on both plans. The docs give no full list of services excluded from the Free plan, only that it excludes services "that could possibly deplete your credits" (such as Savings Plans and Reserved Instances). Lambda, ECR, EventBridge Scheduler, SNS, CloudWatch and SSM are confirmed when each is created.
- Switching off: pause the schedule (the cost stays about the same, since RDS is still running), stop RDS (AWS starts it again after 7 days), or snapshot and delete it (only snapshot storage is billed).
- Redshift is Stretch only, on its own $300 trial, which isn't part of the Free plan.

---

## 11. v0.1 checklist

- [x] Three sources load hourly on AWS without supervision
- [x] Re-running a load is idempotent (test + demo)
- [x] Closing, reopening and suspicious-empty rules are tested
- [x] New matching postings reach my phone, once each (locally, and from AWS since 2026-12-04)
- [ ] Every run is logged, with reconciliation and freshness results
- [x] Failures raise alarms, and the runbook covers them
- [x] README, sources doc and data dictionary are written
- [x] CI is green; no secrets or personal config in the repo

---

## 12. Five-minute demo

1. Architecture diagram.
2. An alert arriving for a real new posting.
3. One posting's lifecycle: opened → missing once → closed, and reopened when it comes back.
4. A suspicious-empty run: alarm fired, nothing closed, and the runbook entry for it.
5. The live dashboard: today's open postings and the Market counts, and one wireframe next to its finished page (after Step 8).
6. One real bug from `DEVLOG.md`.
