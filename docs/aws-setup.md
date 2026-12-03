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

**Free plan end.** The plan ends on 2026-05-30 at the latest, or earlier if the credits run
out. Without an upgrade, the account is suspended and deleted 90 days later (PLAN.md §10).
Reminder: decide by 2026-05-01.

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
| `techjobradar-notify` | `techjobradar.aws.handlers.notify` | outside the VPC | S3 event on `outbox/`, and hourly | send `outbox/` to Telegram, move to `outbox-sent/` |
| `techjobradar-migrate` | `techjobradar.aws.handlers.migrate` | in the VPC | by hand | apply `sql/migrations` to RDS |

Environment variables:
- `TJR_BUCKET`: fetch, load, notify.
- `TJR_CONTACT_EMAIL`: fetch (the User-Agent).
- `DATABASE_URL`: load, migrate. Lambda encrypts environment variables at rest.
- `TJR_TELEGRAM_CHAT_ID` and `TJR_TELEGRAM_TOKEN_PARAMETER` (the SSM SecureString holding
  the bot token): notify.

Settings to remember when the functions are created (6.5):
- **notify: reserved concurrency 1.** Two items queued at once fire two S3 events. Two
  deliveries running together would both read the same pending message and send it twice.
  With a limit of 1, the second event waits; Lambda retries throttled asynchronous events.
- **notify also runs hourly** (6.6). An S3 event fires only for a new item, so a message whose
  send failed would otherwise wait until something new is queued.
- **Timeouts:** fetch 15 minutes (a full run takes about 6), load 5 minutes, notify 2, migrate 1.
- **Memory:** 512 MB for fetch, which mostly waits on the network: 6 minutes × 720 runs is
  about 130,000 GB-seconds a month, inside Lambda's 400,000 free (about $1.70 without it).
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
