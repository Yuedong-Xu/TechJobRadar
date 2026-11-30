# Sources

What each job-board API returns, checked against its official docs and against real calls.
Last checked on 2026-11-29 with `scripts/api_samples.sh`; trimmed responses are in
`tests/fixtures/`. When a connector breaks, re-check here first (see the end of this file).

## At a glance

| | Greenhouse | Lever | Ashby |
|---|---|---|---|
| List request | `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true&pay_transparency=true` | `GET https://api.lever.co/v0/postings/{site}?mode=json` | `GET https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=true` |
| Where the jobs are | `jobs` array, plus `meta.total` | The whole response is an array | `jobs` array, plus `apiVersion` |
| Board doesn't exist | 404, JSON | 404, JSON | 404, plain text (not JSON) |
| Job ID | `id`, integer | `id`, UUID string | `id`, UUID string (undocumented) |
| Description in the list | Yes, HTML-escaped | Yes | Yes |
| Pay in the list | Yes, in cents | Optional field | Yes, in whole currency units |
| Sample (2026-11-29) | Discord: 30 jobs, 318 KB | Palantir: 305 postings, 5.6 MB | Linear: 30 jobs, 422 KB |

All three return descriptions and pay in the list response, so **one request per company
per hour is enough**. No per-job detail requests are needed for these sources.

## Greenhouse Job Board API

Docs: <https://docs.greenhouse.io/job-board.html> (the old `developers.greenhouse.io` address
redirects there).

**Endpoint**
- List: `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs`.
- `content=true` is the only documented list parameter: "include the full post description,
  department, and office of each job post."
- `pay_transparency=true` is documented only for the single-job endpoint
  (`/jobs/{id}`), but it also works on the list: every job then has `pay_input_ranges`.
- No authentication for GET. Only the application POST needs Basic Auth.

**Fields** (per job)
- `id` (integer), `internal_job_id`, `requisition_id`, `title`, `location.name`, `absolute_url`
  (on `job-boards.greenhouse.io`), `language`, `company_name`.
- `updated_at`, `first_published`: ISO 8601 with a UTC offset, e.g. `2026-11-19T21:12:00-05:00`.
- `content`: the description, HTML-escaped (`&lt;p&gt;` instead of `<p>`). Unescape before
  parsing it as HTML.
- `departments[]`, `offices[]`, `metadata[]` (custom fields chosen by the company).
- `pay_input_ranges[]`: `min_cents`, `max_cents`, `currency_type`, `title`, `blurb`.
- Also present, not in the docs' list example: `application_deadline`, `data_compliance`,
  `education`, `ai_disclaimer`, `include_ai_disclaimer`, `ai_opt_out_request_url`.

**Limits**
- "Requests may be rate limited for security and traffic reasons." No numbers are given.
- No pagination is documented, and the sample board came back whole in one response.

**Terms**
- The docs page links no separate API terms.

**Quirks**
- The 404 body for a missing board is `{"status":404,"error":"Job not found"}`: it says
  "job", although the board is what's missing.
- Amounts are in **cents**: `min_cents: 20000000` means USD 200,000.
- A pay range's `title` says what it is. In the sample, 25 jobs had "Base Salary" and 4 had
  "On Target Earnings", which includes commission and is not a base salary.
- A job without pay has `pay_input_ranges: []` (1 of 30 in the sample).
- `blurb` is plain HTML, not escaped, unlike `content`.
- `meta.total` equalled the length of `jobs` (30), so it can be used for reconciliation.

## Lever Postings API

Docs: <https://github.com/lever/postings-api> (README).

**Endpoint**
- List: `GET https://api.lever.co/v0/postings/{site}?mode=json`.
- **EU instance**: companies whose job site is `jobs.eu.lever.co/{site}` live on
  `https://api.eu.lever.co/v0/postings/{site}`. Out of scope by decision (2026-11-29):
  the watchlist targets Canada, so only the global instance is supported. Discovery
  reports `jobs.eu.lever.co` links as unsupported instead of probing them.
- Documented parameters: `skip`, `limit`, `location`, `commitment`, `team`, `department`,
  `level`, `group`. Without `skip` and `limit`, all 305 Palantir postings came back at once.
- No authentication.

**Fields** (per posting)
- `id` (UUID string), `text` (the title), `hostedUrl`, `applyUrl`.
- `categories`: `commitment`, `location`, `team`, `allLocations`, and `department`
  (documented, but absent from all 305 Palantir postings).
- `country` (ISO 3166-1 alpha-2, or null), `workplaceType`.
- `createdAt`: Unix time in **milliseconds**, e.g. `1786469891368`. Not in the docs.
- Description: `description` and `descriptionPlain` (opening + body), `opening`,
  `descriptionBody`, `lists[]` (`text` heading + `content` items), `additional`,
  each with a `...Plain` version.
- Pay: `salaryRange` (`currency`, `interval`, `min`, `max`), `salaryDescription`,
  `salaryDescriptionPlain`. All optional.

**Limits**
- No rate limit is documented for reading. The only documented limit is 2 application POSTs
  per second.

**Terms**
- The README links no terms. It says: "all job postings in the published state are
  publicly viewable. These jobs may be scraped by third parties."

**Quirks**
- The response is a bare array, with no total count: the count is the array length.
- The 404 body for a missing site is `{"ok":false,"error":"Document not found"}`.
- `workplaceType` values seen: `remote`, `hybrid`, `onsite`. The docs say `on-site`.
- None of Palantir's 305 postings had `salaryRange`, and the key was **absent**, not null.
  For such companies, pay can only come from the description text.
- There is no "updated at" field, so changes can only be found by comparing content
  (the fingerprint in PLAN §4).
- The full board can be large: 5.6 MB for 305 postings.

## Ashby Job Postings API

Docs: <https://developers.ashbyhq.com/docs/public-job-posting-api>.

**Endpoint**
- List: `GET https://api.ashbyhq.com/posting-api/job-board/{board_name}`, where the board
  name is the path segment of `jobs.ashbyhq.com/{board_name}`.
- `includeCompensation=true` is the only documented parameter.
- No authentication.

**Fields** (per job)
- `id` (UUID string), `title`, `department`, `team`, `jobUrl`, `applyUrl`.
- `location`, `secondaryLocations[]`, `address.postalAddress`, `isRemote`.
- `workplaceType`: `OnSite`, `Remote` or `Hybrid`.
- `employmentType`: `FullTime`, `PartTime`, `Intern`, `Contract` or `Temporary`.
- `publishedAt`: ISO 8601, "when the job was last published".
- `isListed`, `descriptionHtml`, `descriptionPlain`.
- `compensation` (with `includeCompensation=true`): `compensationTierSummary` (text such as
  `$240K – $320K • Offers Equity`), `scrapeableCompensationSalarySummary`,
  `compensationTiers[]`, and `summaryComponents[]` with `compensationType`, `interval`,
  `currencyCode`, `minValue`, `maxValue`.

**Limits**
- No rate limits, caching or polling guidance are documented.
- No pagination is documented, and the sample board came back whole in one response.

**Terms**
- No terms are linked. The only usage statement: "If you host your own careers page, you can
  use this data to populate it."

**Quirks**
- The 404 body for a missing board is the plain text `Not Found`, not JSON. **Check the
  status code before parsing the body.**
- `id` is not in the docs, yet it is the job's stable ID. If it ever disappears, every Ashby
  posting would look new.
- Amounts are in **whole currency units**: `minValue: 240000` means USD 240,000 (Greenhouse
  uses cents).
- Every job had a `compensation` object, but only 10 of 30 had values. The rest had null
  summaries and an empty `summaryComponents`.
- `summaryComponents` mixes types (for example `Salary` and `EquityCashValue`). Use
  `compensationType == "Salary"` for salary.
- Undocumented field: `shouldDisplayCompensationOnJobPostings` (true for 12 of 30).
- The docs' example shows `compensation` at the top level, but real responses have it on
  each job.
- `publishedAt` can be years old (one Linear job: 2021-04-27), so it is not a "first seen"
  date for our purposes.

## Rules that follow

- **Board exists?** HTTP 404 means the board doesn't exist, for all three sources. HTTP 200
  means it exists, even when the job list is empty.
- **Status before body.** Look at the status code first, and parse JSON only after a 200.
- **One request per company per hour** gets descriptions and pay for all three sources.
- **Pay units differ.** Greenhouse uses cents; Lever and Ashby use whole units. Normalise
  before comparing.
- **"No pay" comes in three forms:** a missing key (Lever), null (Ashby summaries) and an
  empty list (Greenhouse). Treat them all as "no pay".
- **On-target earnings are not base salary.** Keep the Greenhouse range `title` so the two
  can be told apart.

## Not verified yet

- Whether Greenhouse returns `pay_input_ranges` without `pay_transparency=true`. We always
  send it.
- What an existing board with no open jobs returns. Expected: 200 with an empty list.
- Whether Ashby's public API ever returns unlisted jobs (`isListed: false`). The sample had
  none.
- How each API signals rate limiting: status 429? `Retry-After` in seconds or as a date?

## How to re-check

1. Run `sh scripts/api_samples.sh you@example.org` from the project folder. It calls each list
   API once for a real board and once for a missing one, and saves the raw responses to
   `data/samples/` (gitignored).
2. Compare the responses with this file, for example with
   `jq '.jobs[0] | keys' data/samples/greenhouse-discord.json`.
3. Update this file, and refresh `tests/fixtures/` if a response's shape changed
   (see `tests/fixtures/README.md`).
