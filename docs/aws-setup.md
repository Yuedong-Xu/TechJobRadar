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
