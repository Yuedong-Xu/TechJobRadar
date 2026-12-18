# Runbook

What to do when an alarm email arrives, and how to run TechJobRadar day to day. How each piece
was built is in `docs/aws-setup.md`; the design is in PLAN.md §2.

Every command assumes `aws login --region ca-central-1` first. Times are UTC: fetch runs at
:00, load right after it (about :06), notify at :15.

## Where to look first

```
aws logs tail /aws/lambda/techjobradar-fetch  --since 2h      # also -load, -notify, -migrate
aws logs tail /aws/lambda/techjobradar-load   --since 2h --filter-pattern '"Needs a look"'
aws s3 ls s3://$TJR_BUCKET/runs/ | tail -3                     # the newest runs
aws s3 ls s3://$TJR_BUCKET/outbox/                             # alerts waiting to be sent
```

Each invocation ends with one line `{"message": "lambda finished", "handler": ..., "run_id":
..., "exit_code": ...}`. Every line before it carries the same run_id. The human-readable
summary ("Done. Boards fetched …", "Needs a look: …") is in the same log.

## Alarms

Each alarm emails `tjr-alarms` **once, when it fires**. An alarm stays in ALARM while the
problem repeats and returns to OK silently, so one incident is one email. To see whether it
is over: CloudWatch → Alarms, or
`aws cloudwatch describe-alarms --alarm-name-prefix tjr- --query 'MetricAlarms[].[AlarmName,StateValue]'`.

- A suspicious empty also makes load exit with 1, so it fires two alarms: suspicious-empty
  (what happened) and, from its second hour, needs-a-look.
- A new alarm with breaching missing data (`tjr-no-load-3h`) fires once on its own before
  any load has been counted.

### tjr-lambda-errors: a Lambda crashed or timed out

**Means:** an invocation raised an exception, ran out of time or memory. Expected problems
(a board down, a message not sent) don't crash: they exit with 1 (next alarm).

**Check:** find the function and the error.
```
aws logs tail /aws/lambda/techjobradar-<name> --since 1h --filter-pattern '?ERROR ?Task ?Traceback ?"timed out"'
```
- `Task timed out after …`: compare with the timeout (fetch 15 min, load 5, notify 2,
  migrate 1). A fetch near 15 minutes means the watchlist has outgrown one invocation
  (PLAN.md §2: split the run by source).
- `Runtime.OutOfMemory`, or `Max Memory Used` equal to the memory size in the `REPORT` line:
  raise the memory (Configuration → General configuration). fetch used 483 MB of 512 on its
  first run.
- A Python traceback: a bug. Reproduce locally with the same raw files (download
  `raw/<run_id>.tar` within 7 days), fix, test, `make deploy`.
- `ClientError … AccessDenied`: an IAM policy in `aws/iam/` misses an action or prefix.

**Fix and recover:** fetch is never retried (CLAUDE.md rule 5); the next hour runs anyway.
load is retried twice by Lambda; if it still failed, run it again once fixed:
```
aws lambda invoke --function-name techjobradar-load --payload '{"run_id": "<run_id>"}' \
    --cli-binary-format raw-in-base64-out out.json && cat out.json
```
Loading is idempotent, and a run older than one already loaded is skipped, so this is safe.

### tjr-run-needs-a-look: runs finished with exit code 1 in 2 of 3 hours

**Means:** runs completed, but something needs a person, more than once (a single failure
is usually transient and doesn't fire it):
- **fetch:** a board answered `not_found` (moved or renamed) or `failed` (HTTP error after
  retries, timeout).
- **load:** a suspicious empty (also its own alarm, below), or a raw file that couldn't be
  loaded.
- **notify:** a message wasn't sent. It stays in `outbox/` and is retried next hour.
- **load, alerts:** the new postings weren't queued. Nothing was recorded; the next run
  tries again.

**Check:**
```
aws logs tail /aws/lambda/techjobradar-<name> --since 1h --filter-pattern '"Needs a look"'
```

**Fix:**
- A board `not_found` for several hours: the company moved ATS or renamed its board.
  - In `config/watchlist.yaml` (chosen by hand): remove or fix the entry.
  - In `config/watchlist.auto.yaml` (written by discovery): don't edit that file. Delete the
    board's lines in `data/discovery/probed.jsonl` (`"key": "board:<source>:<token>"`) and
    run `make discover`. Discovery reuses a probe for 30 days, and it reads the auto
    watchlist back as a seed source; without its probes, the board is probed again, the 404
    isn't approved, and the board leaves the file.
  - Then `make upload-config`. The next hourly fetch skips it.
  - Its postings stay open in the database: no run sees them any more, so none is ever
    missed. Example: Hankook Tire America, 404 from 2026-12-06, removed on 2026-12-08.
- A board `failed` once: usually the ATS was briefly down. Nothing to do unless it repeats.
- A message not sent for several hours: check the bot token (`make telegram-chat-id` checks
  it) and that the chat still exists. A new token goes into SSM:
  Parameter Store → `/techjobradar/telegram-bot-token` → Edit.

### tjr-suspicious-empty: a big board returned no postings

**Means:** a board with 5 or more open postings came back empty. That is more often an ATS
or network problem than a company closing every role at once, so nothing was closed
(CLAUDE.md rule 3). If it stays empty for 24 hours (`SUSPICIOUS_HOLD`), it is believed: its
postings close after two more runs, load exits with 0 again, and the alarm clears itself.
Example: Nasdaq's Greenhouse board went from 18 postings to 0 on 2026-12-05 05:05 UTC.

**Check:** which board, and whether its page really is empty.
```
aws logs tail /aws/lambda/techjobradar-load --since 2h --filter-pattern '"suspicious empty"'
```
Open the board in a browser (the URL pattern for each source is in `docs/sources.md`).

**Fix:** usually none: the next run with postings clears it. If the company really moved to
another ATS, update the watchlist and `make upload-config`.

### tjr-no-load-3h: no load finished for 3 hours

**Means:** silence. Something upstream stopped, so there is no error to count.

**Check, in order:**
1. Are the schedules enabled? EventBridge → Scheduler → `tjr-fetch-hourly`.
   `aws scheduler get-schedule --name tjr-fetch-hourly --query State`
2. Did fetch run? `aws logs tail /aws/lambda/techjobradar-fetch --since 3h`
3. Did it write the marker? `aws s3 ls s3://$TJR_BUCKET/runs/ | tail -3`
4. Did load start? The S3 event `tjr-runs-to-load` (bucket → Properties → Event
   notifications) must still exist.
5. Is RDS up? `aws rds describe-db-instances --db-instance-identifier techjobradar --query 'DBInstances[0].DBInstanceStatus'`
   A load that can't reach RDS crashes, so `tjr-lambda-errors` fires too.

**Fix:** turn back on what was off. Missed runs need no backfill: the next run fetches every
open posting again. Only postings that opened and closed inside the gap are never seen.

### tjr-fetch-slow: a fetch took over 12 minutes

**Means:** the hourly fetch is close to Lambda's 15-minute limit (it took 6 to 10 minutes in
December 2026). At 15 minutes Lambda stops it: `tjr-lambda-errors` fires, the boards not
reached yet aren't fetched, and no run marker is written, so nothing is loaded that hour.

**Check:**
1. How long it took: `aws logs tail /aws/lambda/techjobradar-fetch --since 1h` ends with
   Lambda's `REPORT` line (`Duration: … ms`).
2. Why: each board's `fetched` line carries its time, so the gaps show which boards or
   sources were slow. Look for `Retrying … after HTTP 429` lines (a source limiting us:
   Workable did, in discovery) and for a jump in the board count after `make discover`. A
   source that still answers 429 after the retries is asked nothing more that hour: its other
   boards are recorded as failed with "not tried: it answered HTTP 429 earlier in this run",
   so nothing on them is closed, and they are fetched the next hour.

**Fix:** split the fetch by source, one invocation and schedule per group of sources (the
fetch handler would take `{"sources": [...]}`; not built yet, as one run still fits). Until
then, a source that keeps answering 429 can be paced more slowly (`SLOWER_ATS` in
`techjobradar/discovery/probe.py`), at the cost of a longer fetch.

## The dashboard

https://d20wxwtekqqf15.cloudfront.net (Step 8; how it is built: `docs/aws-setup.md` §9). It
reads RDS through the api Lambda, so it is as fresh as the latest load, with no cache on
`/api/*`.

**The page doesn't load, or shows "Couldn't load":**
```
curl -s https://d20wxwtekqqf15.cloudfront.net/api/config        # {"public":true} when healthy
aws logs tail /aws/lambda/techjobradar-api --since 1h
```
- HTTP 403 from `/api/*`: CloudFront isn't allowed to call the Function URL. Check the
  function's resource policy (`aws lambda get-policy --function-name techjobradar-api`) names
  the distribution, for both `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction`.
- HTTP 500 with a traceback in the log: a bug, or RDS unreachable (`connection timeout`):
  check the function is still in `tjr-lambda-db`. **No alarm fires for a 500**: FastAPI
  answers it, so Lambda doesn't count an error. A crash or timeout does fire
  `tjr-lambda-errors`.
- The page itself (not `/api/*`) fails: `make deploy-web` again; it rebuilds, uploads and
  invalidates CloudFront's cache.

**Check the live numbers against a hand-written query** (PLAN.md Step 8's "done when"):
```
aws lambda invoke --function-name techjobradar-api --payload '{"check_counts": true}' \
    --cli-binary-format raw-in-base64-out out.json && cat out.json
```
It runs `sql/check_counts.sql` on RDS, read-only; compare with the Market page right after,
before the next load changes the data.

**A board shows "stale" or stays "unknown" on the Health page:** it is no longer fetched,
usually because it left the watchlist. Its postings stay open (a board that isn't fetched
closes nothing). A board removed before migration 0007 never got a status, so it shows
"unknown" rather than "stale" (Hankook Tire America, removed 2026-12-09). Discovery takes a
board out of `config/watchlist.auto.yaml` only when a complete probe finds no postings in
Canada or no board, when it is put on `ignored_boards`, or when it moves to
`config/watchlist.yaml`; the candidates file of that `make discover` shows which. Before
2026-12-18 a board also left when its company disappeared from every seed source (DEVLOG).

**Publish a change:** `make deploy` for the API (with the other functions), `make deploy-web`
for the page.

## Everyday tasks

| Task | How |
|---|---|
| **Switch off** | Disable both schedules: Scheduler → `tjr-fetch-hourly` and `tjr-notify-hourly` → Disable. Nothing is deleted. **RDS keeps billing** (about $15 a month) until it is stopped (Actions → Stop temporarily; AWS restarts it after 7 days) or deleted (turn deletion protection off first) |
| **Switch on** | Enable both schedules. The next hour runs |
| Change the watchlist or alert rules | Edit `config/`, then `make upload-config`. The next run uses them |
| Stop tracking a board that passes the discovery rules (a recruiter, say) | Add it to `ignored_boards` in `config/discovery.yaml` with the reason, run `make discover`, then `make upload-config`. The postings already loaded stay open, and the Health page shows the board as stale |
| Deploy code | Commit, then `make deploy`: builds, pushes `techjobradar:<commit>`, updates all four functions. Then check the next run's logs |
| Roll back | Point the functions at an older image: `aws lambda update-function-code --function-name techjobradar-<name> --image-uri <account>.dkr.ecr.ca-central-1.amazonaws.com/techjobradar:<older commit>`, for each function. ECR keeps the last 5 |
| Add a migration | Add `sql/migrations/000N_….sql`, test locally, `make deploy`, then invoke migrate: `aws lambda invoke --function-name techjobradar-migrate --payload '{}' --cli-binary-format raw-in-base64-out out.json`. It reports what it applied. Deploy between runs (for example at :30) and invoke migrate straight away: the new code may write a column the old schema lacks, and the next :00 load would fail |
| SimplifyJobs renames its internship repo (each year: `Summer2027-Internships`, then `Summer2028-…`) | Rename the board, don't add a new one. A new token would be a new board: the old one is no longer fetched, so its postings never close, and postings that carry over are alerted again. Between runs: add a migration such as `UPDATE core.companies SET board_token = 'Summer2028-Internships' WHERE source = 'simplify' AND lower(board_token) = lower('Summer2027-Internships');`, `make deploy`, invoke migrate, then change the token in `config/watchlist.yaml` and `make upload-config`. The old URL redirects for a while, so this needn't be done the same day |
| Change the database password | Generate one into the clipboard (`openssl rand -base64 32 \| tr -d '/+=\n' \| pbcopy`), save it to `/techjobradar/db-password` first, then RDS → Modify → New master password → Apply immediately, then `make database-url` |
| Look at a raw run | `aws s3 cp s3://$TJR_BUCKET/raw/<run_id>.tar .` within 7 days; it is the `data/raw/` layout |
| Check the cost | Billing → Bills, or Cost Explorer filtered by tag `project=techjobradar`. The `monthly-20usd` budget emails at 50% and 80% |

**Querying RDS.** RDS isn't reachable from the laptop (no public access), so there is no
`psql` session against it. The counts are in load's log (`Done. Files loaded … Open postings
now …`). Step 8's API will read it; until then, a one-off query needs a temporary Lambda in
the VPC.

## Deadlines

- **2027-05-01:** decide whether to upgrade from the Free plan, which ends on 2027-05-30 or
  when the credits run out. Without an upgrade the account is suspended and, 90 days later,
  deleted (PLAN.md §10). After an upgrade, raise RDS backups from 1 to 7 days.
