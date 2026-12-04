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

Each alarm emails `tjr-alarms` when it fires and again when it recovers. A recovery email
alone needs nothing.

- **A new alarm emails once on its own:** its first move from INSUFFICIENT_DATA to OK (or,
  for `tjr-no-load-3h`, to ALARM before any load has been counted).
- **Recovery can lag.** With no new data, CloudWatch evaluates using the most recent periods
  that have data, so a single error keeps the alarm in ALARM for a while after it. Check the
  logs to see whether the problem is still happening, rather than waiting for the OK email.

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

### tjr-run-needs-a-look: a run finished with exit code 1

**Means:** the run completed but something needs a person:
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
- A board `not_found` for several hours: the company moved ATS or renamed its board. Run
  `make discover` locally (it re-probes), or edit `config/watchlist.yaml`, then
  `make upload-config`.
- A board `failed` once: usually the ATS was briefly down. Nothing to do unless it repeats.
- A message not sent for several hours: check the bot token (`make telegram-chat-id` checks
  it) and that the chat still exists. A new token goes into SSM:
  Parameter Store → `/techjobradar/telegram-bot-token` → Edit.

### tjr-suspicious-empty: a big board returned no postings

**Means:** a board with 5 or more open postings came back empty. That is more often an ATS
or network problem than a company closing every role at once, so nothing was closed
(CLAUDE.md rule 3). If it stays empty past the hold period, it is believed and postings start
closing normally.

**Check:** which board, and whether its page really is empty.
```
aws logs tail /aws/lambda/techjobradar-load --since 2h --filter-pattern '"suspicious empty"'
```
Open the board in a browser (the URL pattern for each source is in `docs/sources.md`).

**Fix:** usually none: the next run with postings clears it. If the company really moved to
another ATS, update the watchlist and `make upload-config`.

### tjr-no-load-3h: no load succeeded for 3 hours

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

## Everyday tasks

| Task | How |
|---|---|
| **Switch off** | Disable both schedules: Scheduler → `tjr-fetch-hourly` and `tjr-notify-hourly` → Disable. Nothing is deleted. **RDS keeps billing** (about $15 a month) until it is stopped (Actions → Stop temporarily; AWS restarts it after 7 days) or deleted (turn deletion protection off first) |
| **Switch on** | Enable both schedules. The next hour runs |
| Change the watchlist or alert rules | Edit `config/`, then `make upload-config`. The next run uses them |
| Deploy code | Commit, then `make deploy`: builds, pushes `techjobradar:<commit>`, updates all four functions. Then check the next run's logs |
| Roll back | Point the functions at an older image: `aws lambda update-function-code --function-name techjobradar-<name> --image-uri <account>.dkr.ecr.ca-central-1.amazonaws.com/techjobradar:<older commit>`, for each function. ECR keeps the last 5 |
| Add a migration | Add `sql/migrations/000N_….sql`, test locally, `make deploy`, then invoke migrate: `aws lambda invoke --function-name techjobradar-migrate --payload '{}' --cli-binary-format raw-in-base64-out out.json`. It reports what it applied |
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
