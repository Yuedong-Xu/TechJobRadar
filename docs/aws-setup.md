# AWS setup

How TechJobRadar's AWS account and resources were set up, in order, so the setup can be rebuilt
from nothing and explained. Each section says what was created, the settings that matter, and
why. The design is in PLAN.md §2 and the costs in PLAN.md §10.

Region: `ca-central-1` (Canada Central) for everything, except billing and IAM, which are global.

## 1. Account and sign-in (done 2026-11-30)

1. **Sign-up.** Advanced sign-up (root user), on the **Free plan**, with the Basic (free) support
   plan. The root email is a personal address, not a school one: it is the only way to recover
   the account.
2. **Root MFA.** Security credentials → Assign MFA device → Authenticator app.
3. **Daily user.** IAM → Users → Create user, with console access and the `AdministratorAccess`
   policy, then an MFA device of its own. The root user is kept for billing settings only.
   - IAM Identity Center is AWS's recommended way to manage people across several accounts.
     One person with one account doesn't need it.
4. **Billing access for IAM users.** As root: Account → IAM user and role access to Billing
   information → Activate IAM Access.
5. **Budget.** Budgets → Create budget → Customize → Cost budget:
   - name `monthly-20usd`, monthly, recurring, $20;
   - scope: charge type excludes **Credit**, so the budget tracks real usage instead of the $0
     bill that credits produce. A new account has no cost data yet, so the charge-type values
     only appear after about a day; add the filter then;
   - alerts by email at 50% actual, 80% actual and 100% forecasted.
6. **CLI.** AWS CLI v2 from Homebrew (`brew install awscli`), signed in with
   `aws login --region ca-central-1` as the IAM user.
   - `aws login` stores temporary credentials, and a refresh token that renews them, outside the
     repo. There are no long-lived access keys to leak.
   - The default region is set with `aws configure set region ca-central-1`.
   - Check who the CLI is signed in as with `aws sts get-caller-identity`.

**Free plan end.** The plan ends on 2027-05-30 at the latest, or earlier if the credits run
out. Without an upgrade, the account is suspended and deleted 90 days later (PLAN.md §10).
Reminder: decide by 2027-05-01.

**Claude Code permissions.** `.claude/settings.json` lets read-only AWS commands (`describe-*`,
`list-*`, `get-*`, `s3 ls`, `logs tail`) run without asking. Every command that creates, changes
or deletes something asks first, and so do reads that return secrets (`ssm get-parameter`,
`ecr get-login-password`). Ask rules are checked before allow rules, so they win.

## 2. The Lambda image (code, 2026-12-02; nothing on AWS yet)

One container image serves four functions. Each function sets the image's CMD to its handler
(`techjobradar/aws/handlers.py`):

| Function | Handler | Network | Trigger | Does |
|---|---|---|---|---|
| `techjobradar-fetch` | `techjobradar.aws.handlers.fetch` | outside the VPC | Scheduler, hourly | `config/` → fetch → `raw/<run_id>.tar`, then `runs/<run_id>.json` |
| `techjobradar-load` | `techjobradar.aws.handlers.load` | in the VPC | S3 event on `runs/` | load the run into RDS, queue alerts to `outbox/` |
| `techjobradar-notify` | `techjobradar.aws.handlers.notify` | outside the VPC | Scheduler, 15 minutes past each hour | send `outbox/` to Telegram, move to `outbox-sent/` |
| `techjobradar-migrate` | `techjobradar.aws.handlers.migrate` | in the VPC | by hand | apply `sql/migrations` to RDS |

Environment variables:
- `TJR_BUCKET`: fetch, load, notify.
- `TJR_CONTACT_EMAIL`: fetch (the User-Agent).
- `DATABASE_URL`: load, migrate. Lambda encrypts environment variables at rest.
- `TJR_TELEGRAM_CHAT_ID` and `TJR_TELEGRAM_TOKEN_PARAMETER` (the SSM SecureString holding
  the bot token): notify.

Settings to remember when the functions are created (6.5):
- **notify runs on a schedule only**, at 15 minutes past each hour (6.6), after fetch and
  load. Only one delivery runs at a time, so two can never send the same pending message, and a
  message whose send failed is retried the next hour. The first plan, an S3 event on each new
  `outbox/` item with reserved concurrency 1, doesn't work on a new account: it allows only 10
  concurrent executions in all, and AWS keeps at least 10 unreserved.
- **Timeouts:** fetch 15 minutes (a full run takes about 6), load 5 minutes, notify 2, migrate 1.
- **Memory:** 768 MB for fetch, which mostly waits on the network. The first run on AWS used
  483 of 512 MB, too close; at 768 MB, 6 minutes × 720 runs is about 195,000 GB-seconds a
  month, inside Lambda's 400,000 free.
  1024 MB for load, which runs about 10 seconds (CPU scales with memory). 256 MB for notify
  and migrate.

How the image is built (`aws/Dockerfile`):
- Base: `public.ecr.aws/lambda/python:3.13`, AWS's Lambda image, built for **arm64**
  (Graviton is billed about 20% less than x86 per GB-second).
- `.dockerignore` is an allowlist: only `pyproject.toml`, `techjobradar/` and `sql/` reach
  the build, so `.env`, `config/` and `data/` can never end up in the image.
- `--provenance=false`: Lambda needs a plain image manifest, not the attestation index that
  `docker buildx` adds by default.

Checked locally:
- `make lambda-try` runs the image with the Runtime Interface Emulator (part of the base
  image) and invokes migrate against a throwaway database in the local PostgreSQL. All five
  migrations applied; the database is dropped afterwards.
- `tests/test_aws.py` runs fetch → load → notify against an in-memory fake S3. A fake can't
  prove S3 behaves as documented; the first invocations on AWS check that (6.5).

## 3. S3 bucket (done 2026-12-03)

S3 → Create bucket, in `ca-central-1`. The bucket is where the Lambdas hand work to each other.

| Setting | Value | Why |
|---|---|---|
| Name | `techjobradar-…`, kept in `.env` as `TJR_BUCKET` | Bucket names are global across all AWS accounts; no personal details in it |
| Object Ownership | ACLs disabled (`BucketOwnerEnforced`) | Every object belongs to the account; access is managed by IAM policies only |
| Block Public Access | all four on | The watchlists show where I'm applying. Even a wrong policy added later can't make the bucket public |
| Versioning | disabled | The outbox copies and deletes on every send; old versions would pile up and be billed. Raw data is kept for 7 days anyway |
| Default encryption | SSE-S3 (AES256) | Free. SSE-KMS adds a charge per request |
| Object Lock | disabled | It would stop the outbox and the lifecycle rules from deleting |
| Tag | `project=techjobradar` | To find the project's cost in Cost Explorer |

Prefixes (S3 has no folders; a prefix appears with its first object):

| Prefix | Holds | Written by → read by | Lifecycle rule |
|---|---|---|---|
| `config/` | watchlists, alert rules | `make upload-config` → fetch, load | none: needed every hour |
| `raw/` | one tar per run, about 51 MB | fetch → load | `expire-raw`: 7 days; incomplete multipart uploads aborted after 1 day |
| `runs/` | one marker per run, triggers load | fetch → load | `expire-runs`: 7 days |
| `outbox/` | alerts waiting to be sent | load → notify | none: a pending alert must never expire unsent |
| `outbox-sent/` | alerts sent | notify | `expire-outbox-sent`: 30 days |

- **Why 7 days of raw data:** the database keeps each posting's current state (PLAN.md §2
  decision 3), so a raw run is only useful for debugging and reloading a recent run. Storage
  stays at about 8.6 GB (about $0.2 a month) instead of growing about 37 GB a month.
- **After 7 days a raw run is gone for good:** there is no versioning, and the laptop no
  longer receives runs. Download one within 7 days with
  `aws s3 cp s3://$TJR_BUCKET/raw/<run_id>.tar .`
- **Incomplete multipart uploads:** boto3 uploads the tar in parts. Parts of a failed upload
  don't show in the object list, but are billed until aborted.
- Prefixes in the rules end with `/`, so `raw/` doesn't also match a prefix such as `rawdata/`.

Config uploaded with `make upload-config` (needs `TJR_BUCKET` in `.env`).
Run it again after every `make discover` or change to `config/alerts.yaml`.

Checked with read-only commands: `aws s3api get-public-access-block`, `get-bucket-versioning`,
`get-bucket-encryption`, `get-bucket-ownership-controls`, `get-bucket-tagging` and
`get-bucket-lifecycle-configuration`, all with `--bucket $TJR_BUCKET`.

## 4. Network, RDS and secrets (done 2026-12-04)

### Network: the default VPC, no NAT

RDS lives in the default VPC (`172.31.0.0/16`, three subnets in three Availability Zones),
with no public IP. Lambdas that need the database (load, migrate) run in the same VPC; the
others (fetch, notify) run outside it, where they have the internet. Nothing in the VPC
reaches the internet, so there is no NAT gateway (PLAN.md §2 decision 4).

| Resource | Settings | Why |
|---|---|---|
| Security group `tjr-lambda-db` | no inbound rules; all outbound | Attached to load and migrate. It is the identity that `tjr-rds` lets in |
| Security group `tjr-rds` | inbound TCP 5432 from `tjr-lambda-db` only | Access is granted to a group, not an IP range: a Lambda's IP changes, its group doesn't. Security groups are stateful, so replies need no rule |
| S3 gateway endpoint | `com.amazonaws.ca-central-1.s3`, type Gateway, on the main route table | Free. Lets load reach S3 (`raw/`, `config/`, `outbox/`) from inside the VPC. An interface endpoint would cost about $7–8 a month each |

### RDS: `techjobradar`

RDS → Create database → **Full configuration** (Easy create picks defaults that can't all be
changed later).

| Setting | Value | Why |
|---|---|---|
| Engine | PostgreSQL 16.16 | Same major version as local Docker and the tests. Not Aurora: its smallest setup costs several times more |
| Template / deployment | Free tier, Single-AZ | Multi-AZ adds one or two standby instances and doubles the bill or more. A missed hour is filled by the next run |
| Extended Support | off | Paid, and only charged past a major version's end of standard support |
| Class | `db.t4g.micro` (Graviton, 2 vCPU, 1 GiB) | Smallest class; the database is written about 10 seconds an hour |
| Storage | 20 GiB gp3, autoscaling **off** | Minimum size; the data is a few hundred MB. gp3 has a 3,000 IOPS baseline at any size; gp2 scales with size. Autoscaled storage can't shrink, so a runaway write should fill the disk and alarm, not grow the bill |
| Master user | `tjr_admin`, self-managed password | Not the default `postgres`. Secrets Manager costs $0.40 a secret a month; SSM is free |
| Initial database | `techjobradar` | Without it RDS creates no database. It can't be set later |
| Public access | **No** | No public IP: only resources in the VPC can reach it |
| Security group | `tjr-rds` only (`default` removed) | The default group allows all traffic from its own members |
| Encryption | on, `aws/rds` key | Free. It can't be turned on after creation |
| Backups | 1 day, point-in-time restore | The Free plan refuses more than this. See below |
| Monitoring | Database Insights Standard; per-query metrics, Enhanced Monitoring and log exports off | The basic CPU and storage metrics are free; the rest writes to CloudWatch Logs and is billed |
| Minor version upgrade | automatic | 16.x security fixes; never a new major version |
| Deletion protection | on | Turn it off in Modify before deleting on purpose |
| Tags | `project=techjobradar`, copied to snapshots | Cost Explorer |

Cost: about $15–16 a month (instance about $13, storage about $2.5), from Free plan credits.

**Why 1 day of backups is enough.** Most of the data can be rebuilt from the source: the next
fetch returns every open posting. What can't is `ops.alerts_sent`: losing it re-sends alerts
already sent (a duplicate, never a lost alert) and resets `first_seen`. After an upgrade from
the Free plan, raise the retention to 7 days in Modify.

**The master password.** RDS shows an auto-generated password once, on the page after Create;
a refresh loses it. Instead the password is generated locally, alphanumeric only, so it needs
no escaping in `DATABASE_URL`, and goes straight to the clipboard without being shown:

```
openssl rand -base64 32 | tr -d '/+=\n' | pbcopy
```

It is saved to SSM first, then set on RDS with Modify → New master password → Apply
immediately. SSM holds the only copy; setting RDS second means a failed Modify can simply be
retried.

### SSM Parameter Store

| Parameter | Holds | Read by |
|---|---|---|
| `/techjobradar/db-password` | the RDS master password | `make deploy` (6.5), which copies it into the `DATABASE_URL` of load and migrate |
| `/techjobradar/telegram-bot-token` | the Telegram bot token | notify, at run time |

Both are SecureString (encrypted with the free `alias/aws/ssm` key), Standard tier (free).
- The `/techjobradar/` path lets an IAM policy allow exactly this project's parameters.
- load and migrate can't read SSM from inside the VPC without a paid interface endpoint,
  which is why the password reaches them as an environment variable (encrypted at rest by
  Lambda) instead.
- Never paste either value into chat, a commit, or a terminal that logs.

Checked with read-only commands: `aws rds describe-db-instances --db-instance-identifier
techjobradar` and `aws ssm describe-parameters` (names and types only, nothing decrypted).

## 5. ECR, IAM roles and the Lambdas (done 2026-12-04)

### ECR repository `techjobradar`

| Setting | Value | Why |
|---|---|---|
| Visibility | private | |
| Tag mutability | mutable | Tags are git commits, so they don't change anyway; immutable would refuse a re-deploy of the same commit |
| Encryption | AES-256 | Free; KMS is billed per request |
| Scan on push | on, Basic | Free check of the image's OS packages against known CVEs |
| Lifecycle rule | keep the last 5 images | Each image is about 230 MB compressed, billed at $0.10 per GB-month. Older ones are only for rollbacks |

The first image (`961c259`) was pushed by hand with the build and push half of `deploy.sh`,
since the functions didn't exist yet. Its scan found 4 HIGH findings, all in `rpm` from the
AWS base image: the package manager, which the functions never run. A rebuild picks up AWS's
fixed base image; check the findings after each deploy in ECR → the image → Vulnerabilities.

Lambda stores the image **digest**, not the tag, so pushing a new image changes nothing until
`update-function-code` runs (`make deploy`).

### IAM roles: one per function, least privilege

IAM → Roles → Create role → AWS service → Lambda. The trust policy lets only
`lambda.amazonaws.com` assume the role.

| Role | Policies | Why |
|---|---|---|
| `tjr-migrate-role` | `AWSLambdaVPCAccessExecutionRole` | Network interfaces in the VPC, and CloudWatch Logs. Nothing else: migrate reads only the SQL in its image |
| `tjr-fetch-role` | `AWSLambdaBasicExecutionRole`, inline `aws/iam/fetch.json` | Logs; read `config/`; write `raw/` and `runs/` |
| `tjr-load-role` | `AWSLambdaVPCAccessExecutionRole`, inline `aws/iam/load.json` | VPC and logs; read `config/`, `raw/`, `outbox-sent/`; write `outbox/` |
| `tjr-notify-role` | `AWSLambdaBasicExecutionRole`, inline `aws/iam/notify.json` | Logs; list, read and delete `outbox/`; write `outbox-sent/`; read the one SSM parameter holding the bot token |

migrate's role was made in the console. The other three were made with the CLI from the files
in `aws/iam/` (`BUCKET` replaced by the bucket name): `aws iam create-role` with
`lambda-trust.json`, `attach-role-policy`, then `put-role-policy`.

- **Why fetch and load may list the bucket.** Without `s3:ListBucket`, S3 answers a read of a
  missing key with 403 Access Denied instead of 404, so as not to reveal which keys exist. The
  code relies on "missing": load skips alerts when `config/alerts.yaml` isn't there, and the
  outbox checks whether a message was already sent. notify never needs that, so it may list
  `outbox/` only.
- **No KMS permission for the token.** The `aws/ssm` key is AWS managed; its key policy lets
  principals in the account decrypt through SSM. Confirmed by notify's first run.
- Each role writes one kind of thing, so a compromised fetch (it handles data from the
  internet) can't read the bot token or touch the outbox.

### Lambda `techjobradar-migrate`

Lambda → Create function → Container image, `techjobradar:<commit>`, **arm64**, existing role
`tjr-migrate-role`; Advanced settings → Enable VPC: default VPC, all three subnets (an
Availability Zone can fail), security group `tjr-lambda-db` only.

Then: Image tab → Image configuration → CMD override `techjobradar.aws.handlers.migrate`;
Configuration → General configuration: 256 MB, timeout 1 minute (the default 3 seconds is
shorter than a cold start); tag `project=techjobradar`.

`DATABASE_URL` is set by `make database-url` (`aws/set-database-url.sh`), never typed in the
console. It reads the password from SSM into a private temp directory, builds
`postgresql://tjr_admin:…@<endpoint>:5432/techjobradar?sslmode=require`, keeps the function's
other variables, and hides the CLI's response, which echoes every variable.

First invocation (`aws lambda invoke --function-name techjobradar-migrate`): all five
migrations applied, 0.4 s of work after a 5.9 s cold start (pulling the image, starting
Python), 109 of 256 MB used. A second invocation applied nothing.

### fetch, load and notify

Made like migrate, by `make create-functions` (`aws/create-functions.sh`), once. It takes the
image and the VPC settings from migrate and the bucket, contact email and chat id from `.env`,
and creates the log groups with 14 days of retention (Lambda would otherwise create them on
first use and keep logs forever). Then `make database-url` sets `DATABASE_URL` on load.

| Function | Memory | Timeout | Network | Environment |
|---|---|---|---|---|
| fetch | 768 MB | 15 min | outside the VPC | `TJR_BUCKET`, `TJR_CONTACT_EMAIL` |
| load | 1024 MB | 5 min | VPC, `tjr-lambda-db` | `TJR_BUCKET`, `DATABASE_URL` |
| notify | 256 MB | 2 min | outside the VPC | `TJR_BUCKET`, `TJR_TELEGRAM_CHAT_ID`, `TJR_TELEGRAM_TOKEN_PARAMETER` |

**Account limit.** A new account allows 10 concurrent Lambda executions (1,000 is the usual
default), and AWS keeps at least 10 unreserved, so no function can have reserved concurrency.
Ten is enough: one fetch, one load and one notify at most run at a time. notify therefore runs
on a schedule instead of on each `outbox/` item (§2).

### First run by hand (2026-12-04)

| Step | Invocation | Result |
|---|---|---|
| fetch | `aws lambda invoke --function-name techjobradar-fetch` | 411 boards fetched, none failed; 51.8 MB `raw/<run_id>.tar` and `runs/<run_id>.json`. 351 s, 483 of 512 MB, so fetch now has 768 MB |
| load | the same, with payload `{"run_id": "<run_id>"}` | 411 files, 39,917 open postings, none needing a look; 30 postings queued in 2 messages. 19 s, 507 of 1024 MB |
| notify | the same, with `{}` | both messages sent to Telegram and moved to `outbox-sent/` |

RDS started empty, so the first run alerted every posting that matched (the laptop had sent 32).
Later runs alert only new ones.

## 6. Triggers: Scheduler and the S3 event (done 2026-12-04)

```
:00  Scheduler tjr-fetch-hourly ──> fetch ──> raw/<run_id>.tar, then runs/<run_id>.json
                                                        │ S3 event tjr-runs-to-load
                                                        v
                                                       load ──> RDS, outbox/
:15  Scheduler tjr-notify-hourly ─> notify ──> Telegram, outbox-sent/
```

| Trigger | Settings | Why |
|---|---|---|
| `tjr-fetch-hourly` (console) | `cron(0 * * * ? *)`, UTC, flexible window off; target fetch, payload `{}`; retries 2 within 30 minutes; role created by the console | Cron, not rate: a rate counts from creation, so notify couldn't be placed after fetch. UTC like the run ids. Scheduler's retries cover failed deliveries to Lambda (throttling), not a failed fetch; its default (185 attempts over 24 hours) would collide with later runs |
| `tjr-runs-to-load` (S3 → Properties → Event notifications) | prefix `runs/`, suffix `.json`, event `s3:ObjectCreated:Put`; target load | load starts as soon as fetch finishes, whatever fetch took. The marker is written after the tar, so load never sees a half-uploaded run. S3 added a resource-based policy to load allowing only this bucket in this account to invoke it |
| `tjr-notify-hourly` (CLI) | `cron(15 * * * ? *)`, UTC; target notify; role `tjr-scheduler-notify-role` | Fetch takes about 6 minutes and load about 20 seconds, so the outbox is filled by :15. See §2 for why not an S3 event |

`tjr-scheduler-notify-role` comes from `aws/iam/scheduler-trust.json` (only EventBridge
Scheduler, only for schedules in this account: `aws:SourceAccount` guards against the
confused-deputy problem) and `aws/iam/scheduler-notify.json` (invoke notify, nothing else),
with `ACCOUNT` replaced by the account id.

**fetch is never retried by Lambda.** Lambda retries a failed asynchronous invocation twice
by default, so a crash would fetch every board three times in an hour, against CLAUDE.md
rule 5. `put-function-event-invoke-config --maximum-retry-attempts 0` on fetch (also in
`make create-functions`). load keeps the two retries: it is idempotent, and a retry helps
when the database is briefly unreachable.

**Switching TechJobRadar off:** disable both schedules (Scheduler → the schedule → Disable).
Nothing is deleted; RDS keeps running and billing until it is stopped or deleted.

## 7. Alarms (done 2026-12-04)

```
Lambda logs ── metric filters ──> TechJobRadar/* metrics ─┐
AWS/Lambda Errors, Duration ─────────────────────────────┴─> alarms ──> SNS tjr-alarms ──> email
```

**SNS topic `tjr-alarms`** (console): Standard (FIFO can't send email), display name
`TechJobRadar`, no encryption (an alarm message holds no secret, and an encrypted topic needs
a KMS key policy that lets CloudWatch publish), one email subscription. The subscription only
receives mail after the confirmation link in AWS's first email is clicked.

**Alarms.** `tjr-lambda-errors` was made in the console; the metric filters and the other
four by `make create-alarms` (`aws/create-alarms.sh`), which also holds the first one so the
whole set can be rebuilt. `tjr-fetch-slow` was added in Step 10 (2026-12-18). Each alarm emails once, when it fires; recovery sends nothing
(changed 2026-12-05, see below).

| Alarm | Metric | Fires when | Missing data |
|---|---|---|---|
| `tjr-lambda-errors` | `AWS/Lambda` `Errors`, all functions | ≥ 1 in 5 minutes: a crash, timeout or out-of-memory | not breaching: no run, no error |
| `tjr-run-needs-a-look` | `RunsNeedingALook`: `"lambda finished"` with `exit_code` 1, any function | ≥ 1 in **2 of the last 3 hours**: a board failed, or an alert wasn't queued or sent, more than once | not breaching |
| `tjr-suspicious-empty` | `SuspiciousEmpty`: load's `"suspicious empty…"` line | ≥ 1 in either of the last 2 hours | not breaching |
| `tjr-no-load-3h` | `LoadsFinished`: load's `"lambda finished"`, exit code 0 or 1 | < 1 for 3 hours in a row | **breaching**: when nothing runs, nothing is counted |
| `tjr-fetch-slow` | `AWS/Lambda` `Duration` of `techjobradar-fetch`, the longest in the hour | > 12 minutes (720,000 ms): Lambda stops it at 15 | not breaching |

- `tjr-no-load-3h` is the one that catches silence: a disabled schedule, or a fetch that never
  started, produces no error to count.
- The filter patterns were checked with `aws logs test-metric-filter` against real log lines
  and edited copies, before the filters were created. JSON patterns skip non-JSON lines, so
  Lambda's own text copy of each log line is never counted twice.
- **Changed on 2026-12-05** after a day of email (DEVLOG):
  - Hourly periods for the hourly alarms. With 5-minute periods, an event at :06 each hour
    turned the alarm to ALARM and, 5 quiet minutes later, back to OK, every hour. Looking at
    the last 2 or 3 hours keeps it in ALARM while the event repeats.
  - needs-a-look waits for 2 of 3 hours: a board failing once is usually the ATS briefly down.
  - No recovery emails: they need no action.
  - `LoadsFinished` replaced `LoadsSucceeded`, which counted exit code 0 only. Exit code 1
    means "finished, but something needs a look"; counting only 0 made a suspicious empty
    look like no run at all.
- Costs nothing: CloudWatch includes 10 alarms and 10 custom metrics a month (5 and 3 used;
  `Duration` is Lambda's own metric, not a custom one);
  SNS includes 1,000 emails.
- **Rejected for now: a reconciliation alarm** (open postings stored ≠ the count the API
  returned). Nothing computes that count yet; decide after the 3-day unattended run.

**Forced failure (2026-12-04).** `aws lambda invoke --function-name techjobradar-load
--payload '{"run_id": "does-not-exist"}'` fails on S3 404 before touching the database. The
ALARM email for `tjr-lambda-errors` arrived within a minute. An alarm also emails on its
first move from INSUFFICIENT_DATA to OK, so one OK email can arrive before any failure. (The 404, not 403, also confirms load's `s3:ListBucket`.)

**First unattended run (2026-12-04, 22:00 UTC).** Scheduler started fetch at 22:00:23
(411 boards, none needing a look, 352 s, 485 of 768 MB); the `runs/` marker at 22:06 started
load (42 new postings, 39,959 open, 1 queued for an alert, 17 s); Scheduler started notify at
22:15, which sent it to Telegram (2.5 s). `tjr-no-load-3h` returned to OK at 22:07, and
`tjr-lambda-errors` 15 minutes after the forced failure.

## 8. Three days unattended (2026-12-04 to 2026-12-08)

From 2026-12-04 22:00 UTC to 2026-12-09 01:00 UTC, 99 hours:

| Check | Result |
|---|---|
| Hourly runs | fetch, load and notify each ran every hour: none missing, none doubled, no crash |
| Exit codes | notify always 0. load 1 for 21 hours (Nasdaq's suspicious empty). fetch 1 from 2026-12-06 06:00 UTC (Hankook Tire America's board answers 404) |
| Database | every run loaded all 411 boards; about 40,000 open postings, with new and closed ones each hour |
| Alarms | `tjr-lambda-errors` and `tjr-no-load-3h` silent after the fix; `tjr-run-needs-a-look` in ALARM since 2026-12-06 for Hankook |
| Cost, excluding credits | about $0.52 a day, almost all RDS: about $16 a month, as PLAN.md §10 estimated |

- **Nasdaq** (Greenhouse): 18 postings to 0 on 2026-12-05 05:05 UTC. Held as a suspicious empty
  for 24 hours, then believed; its postings closed in the following runs. Its alarm emails led
  to the 2026-12-05 alarm fix (DEVLOG).
- **Hankook Tire America** (Greenhouse, `hankooktireamericacorp`): HTTP 404 every hour since
  2026-12-06 06:00 UTC. A board that isn't found closes nothing (CLAUDE.md rule 3), so its
  postings stay open in the database until it is dealt with. While it lasts,
  `tjr-run-needs-a-look` stays in ALARM and can't email about a new problem of the same kind.

## 9. The dashboard (Step 8, done 2026-12-18)

```
viewer ──https──> CloudFront d20wxwtekqqf15.cloudfront.net
                    ├── /api/*  ──OAC-signed──> Lambda Function URL (IAM auth) ──> techjobradar-api ──> RDS
                    └── /       ──OAC-signed──> S3 tjr-site-<account> (private)
```

One domain serves both the page and the API, so the browser needs no CORS. Neither origin is
reachable without CloudFront: the bucket and the Function URL both answer 403 to anything
unsigned. Cost: about $0 a month (CloudFront's always-free 1 TB and 10 million requests,
Lambda's free tier, a few cents of S3). No API Gateway, no custom domain.

Order matters: the migrations went first (`make deploy` just after a load, then migrate, at
00:27 UTC), because the new loader writes migration 0007's columns.

### Lambda `techjobradar-api`

| Setting | Value | Why |
|---|---|---|
| Image | the same `techjobradar` image, CMD `techjobradar.aws.handlers.api` | one image, five entry points; `make deploy` updates it with the rest |
| Role | `tjr-api-role`: only `AWSLambdaVPCAccessExecutionRole` | logs and VPC network interfaces; no S3, no SSM |
| Network | the default VPC, its 3 subnets, security group `tjr-lambda-db` | like load: RDS accepts only that group |
| Memory, timeout | 512 MB, 15 s | a dashboard query takes milliseconds; 15 s stops a stuck request early |
| Environment | `TJR_PUBLIC=1`, `DATABASE_URL` (from `aws/set-database-url.sh api`) | public mode (techjobradar/api/app.py); the password never leaves SSM and the function |
| Function URL | auth type `AWS_IAM` | only signed requests: CloudFront's, through its OAC |
| Logs | `/aws/lambda/techjobradar-api`, 14 days | like the other four |

```
aws logs create-log-group --log-group-name /aws/lambda/techjobradar-api
aws logs put-retention-policy --log-group-name /aws/lambda/techjobradar-api --retention-in-days 14
aws lambda create-function --function-name techjobradar-api --package-type Image \
    --code ImageUri=<account>.dkr.ecr.ca-central-1.amazonaws.com/techjobradar:<tag> \
    --image-config Command=techjobradar.aws.handlers.api --architectures arm64 \
    --role arn:aws:iam::<account>:role/tjr-api-role --memory-size 512 --timeout 15 \
    --vpc-config SubnetIds=<3 default subnets>,SecurityGroupIds=<tjr-lambda-db> \
    --environment 'Variables={TJR_PUBLIC=1}'
aws/set-database-url.sh api
aws lambda create-function-url-config --function-name techjobradar-api --auth-type AWS_IAM
```

In zsh, write `${ACCOUNT}:role`, not `$ACCOUNT:role`: zsh reads `:r` as a modifier and drops
it.

### S3 bucket `tjr-site-<account>`

Its own bucket, not a prefix of the pipeline's bucket: a mistake in its policy can then never
expose `config/` (the watchlists and alert rules). All four public-access blocks on, default
encryption (SSE-S3). Its policy lets one principal read: CloudFront, for this distribution only.

```json
{"Effect": "Allow", "Principal": {"Service": "cloudfront.amazonaws.com"},
 "Action": "s3:GetObject", "Resource": "arn:aws:s3:::tjr-site-<account>/*",
 "Condition": {"StringEquals": {"AWS:SourceArn": "arn:aws:cloudfront::<account>:distribution/EOVDVDXC0YCPT"}}}
```

### CloudFront distribution `EOVDVDXC0YCPT`

| Setting | Value | Why |
|---|---|---|
| Origin `site` | the bucket's regional endpoint, OAC `tjr-site-s3` (sign always) | the bucket stays private |
| Origin `api` | the Function URL's domain, HTTPS only, OAC `tjr-api-lambda` (sign always) | CloudFront signs each request with SigV4; the URL refuses unsigned ones |
| Default behaviour → `site` | `Managed-CachingOptimized`, compress, redirect HTTP to HTTPS | static files cache at the edge; `make deploy-web` sets each file's Cache-Control |
| `/api/*` → `api` | `Managed-CachingDisabled`; `Managed-AllViewerExceptHostHeader`; GET and HEAD only | always fresh data; query strings pass through; a Function URL rejects any Host but its own; the API is read-only |
| Both | `Managed-SecurityHeadersPolicy` | HSTS, nosniff, frame options, at no cost |
| Default root object | `index.html` | `/` serves the page; the hash (`#/market`) never reaches the server, so no rewrite rules |
| Price class | `PriceClass_100` (North America and Europe) | the viewers are here; fewer edge locations, same free tier |
| Certificate | the default `*.cloudfront.net` | free; a custom domain would add Route 53 ($0.50 a month) and a domain |

The Lambda's resource policy allows `lambda:InvokeFunctionUrl` and `lambda:InvokeFunction` to
`cloudfront.amazonaws.com` for this distribution's ARN only; a newly created Function URL needs
both for OAC.

### Publish and check

```
make deploy-web      # build, upload (assets cached a year, index.html no-cache), invalidate /*
aws lambda invoke --function-name techjobradar-api --payload '{"check_counts": true}' \
    --cli-binary-format raw-in-base64-out out.json && cat out.json
```

`.env` needs `TJR_SITE_BUCKET=tjr-site-<account>` and `TJR_DISTRIBUTION_ID=EOVDVDXC0YCPT` for
`make deploy-web`.

First check, 2026-12-18 00:40 UTC: every Market number on the live site matched the
hand-written queries run on RDS by `{"check_counts": true}` (42,262 open postings, 3,800 new
this week, the top 20, the regions and the workplace types). Direct requests to the bucket and
to the Function URL answered 403; `for_me` answered 403 on the public site.
