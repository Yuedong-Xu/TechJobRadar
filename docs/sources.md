# Sources

What each job-board API returns, checked against its official docs and against real calls.
Greenhouse, Lever and Ashby were last checked on 2026-11-29, Workable on 2026-12-17, with
`make api-samples` (`scripts/api_samples.sh`); trimmed responses are in `tests/fixtures/`.
When a connector breaks, re-check here first (see the end of this file). The APIs checked
and not used, with the reasons, are under "Job-board APIs looked at, not used".

## At a glance

| | Greenhouse | Lever | Ashby | Workable |
|---|---|---|---|---|
| List request | `GET https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true&pay_transparency=true` | `GET https://api.lever.co/v0/postings/{site}?mode=json` | `GET https://api.ashbyhq.com/posting-api/job-board/{board_name}?includeCompensation=true` | `GET https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true` |
| Where the jobs are | `jobs` array, plus `meta.total` | The whole response is an array | `jobs` array, plus `apiVersion` | `jobs` array, plus `name` and `description` (the company's) |
| Board doesn't exist | 404, JSON | 404, JSON | 404, plain text (not JSON) | 404, plain text (not JSON) |
| Job ID | `id`, integer | `id`, UUID string | `id`, UUID string (undocumented) | `shortcode`, 10 characters |
| Description in the list | Yes, HTML-escaped | Yes | Yes | Yes, HTML (with `details=true`) |
| Pay in the list | Yes, in cents | Optional field | Yes, in whole currency units | No |
| Sample | Discord (2026-11-29): 30 jobs, 318 KB | Palantir (2026-11-29): 305 postings, 5.6 MB | Linear (2026-11-29): 30 jobs, 422 KB | Genetec (2026-12-17): 122 jobs in 157 entries, 1.35 MB |

All four return descriptions in the list response, and all but Workable return pay there,
so **one request per company per hour is enough**. No per-job detail requests are needed
for these sources.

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
- `offices[]` can name places that `location.name` leaves out. In the Step 2 data, 93 of
  2,575 jobs had a Canadian office that `location.name` didn't show. Affirm's "Remote US"
  jobs, for example, also list the office "Remote Canada". The location checks read both,
  but the stored `location` is `location.name` only.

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
- `isRemote` is true for hybrid jobs too: all 246 hybrid jobs in the Step 2 data had it.
  `workplaceType` (`Remote`, `Hybrid`, `OnSite`) tells them apart, so the location code uses
  that instead.
- `address.postalAddress.addressRegion` can name the province when `location` doesn't. In
  the Step 4 data, 66 jobs in Canada named Ontario only there, for example a hybrid job
  whose `location` is just "Canada". The Ontario check reads it.
- Links spell some board names with capitals (`Crusoe`, `Perplexity`, `Sierra`), and five
  boards appear in the SimplifyJobs lists in both spellings. The API accepted the capitalized
  spellings as written in the 2026-11-29 bulk run. Discovery treats tokens as case-insensitive
  and keeps the first spelling seen. Whether the lower-case spellings work too wasn't checked.

## Workable widget API

Docs: Workable's help article on its public endpoints,
<https://help.workable.com/hc/en-us/articles/115012771647>.

**Endpoint**
- Documented: `GET https://www.workable.com/api/accounts/{subdomain}?details=true`.
  `details=true` "means you also want to fetch the job descriptions". The article also
  documents `/locations` and `/departments` (not used).
- That address answers 302 to
  `https://apply.workable.com/api/v1/widget/accounts/{subdomain}?details=true`. The connector
  requests the second address directly: one request instead of two.
- The subdomain is the path segment of `apply.workable.com/{subdomain}`, and it is
  case-sensitive: `genetec-inc` works, `Genetec-Inc` gives 404.
- No authentication.

**Fields**
- Top level: `name` (the company; discovery shows it as the board name), `description` (the
  company's, HTML) and `jobs[]`.
- Per job: `shortcode` (the stable ID; there is no `id`), `title`, `code`, `department`,
  `employment_type` (`Full-time`, `Contract`, `Temporary` or empty), `telecommuting` (true or
  false), `url` (`https://apply.workable.com/j/{shortcode}`), `shortlink`, `application_url`,
  `published_on` and `created_at` (a date only, such as `2024-11-20`), `country`, `city`,
  `state`, `education`, `experience`, `function`, `industry`, and `description` (HTML, only
  with `details=true`).
- `locations[]`: `country`, `countryCode` (ISO 3166-1 alpha-2), `city`, `region`, `hidden`.
- No pay field.

**Limits**
- No limit is documented for the public endpoints (Workable's authenticated API allows
  "10 requests per 10 seconds"), but there is one, and it is stricter. On 2026-12-18
  discovery's guesses, about one request every 2 to 3 seconds, got HTTP 429 from Cloudflare
  after about 25 requests, and the limit lifted about 4 minutes after the last one. One
  request every 4 seconds for 4 minutes (60 requests) got none, but a discovery run started
  right after it got 429 within its first few Workable requests, 5 seconds apart. So the
  limit also counts a longer window, whose size wasn't measured.
- The 429s say `Retry-After: 0` while the limit still holds. The client never waits less than
  its own backoff (DEVLOG, 2026-12-18).
- Discover and fetch leave 5 seconds between two Workable requests (`SLOWER_ATS` in
  `techjobradar/discovery/probe.py`). The next discovery run, 10 minutes after the last 429,
  made 250 Workable requests at that pace (230 of them in one 19-minute stretch) and got no
  429. Each board is fetched once an hour.
- An ATS that still answers 429 after the client's retries is asked nothing more in that run
  (`Throttle.rest`, for every ATS). Discover records the seeds it skipped as not tried, so the
  next run probes them; fetch records the boards it skipped as failed, so nothing on them is
  closed, and fetches them the next hour.

**Terms**
- Workable's terms of service (last updated 2026-11-24) bind its customers. They say nothing
  about reading the public endpoints, scraping or robots, and there are no terms for
  visitors.
- `apply.workable.com/robots.txt` allows everything (an empty `Disallow:`) and says
  `Content-Signal: search=yes, ai-input=yes, ai-train=no`. `www.workable.com/robots.txt`
  disallows only `/user_password_resets`, `/admin`, `/auth/google` and `/j/`.
- So Workable is fetched (decided 2026-12-17, Step 10).

**Quirks**
- **A job is listed once for each place.** The entries share the `shortcode`; only `city`,
  `state`, `country` and `locations` differ. Genetec on 2026-12-17: 157 entries, 122 jobs, 18
  of them listed more than once (up to 5 times). The connector joins the entries into one job
  that keeps every place in `locations` (`extract_jobs`), so the loader sees each job once and
  `job_count` counts jobs, not entries. The raw file keeps the response as it came.
- The 404 body for a missing account is the plain text `Not Found`, like Ashby's. An account
  that exists but has no jobs answers 200 with an empty list, and guessed names often find one:
  on 2026-12-18, 10 of 18 names tried were empty accounts, among them `rbc`, `td` and `bmo`,
  surely not the banks'. So discovery takes Workable boards only from links and never guesses
  a name there (`LINKS_ONLY` in `techjobradar/discovery/probe.py`, decided 2026-12-18): a guess
  spends the tight rate limit, and a guessed board is never tracked without my review anyway.
- Some accounts are recruiters that post other companies' jobs, hundreds at a time: Weekday AI
  (996 jobs), Fuku (956), Raydar (917) and HireHawk (63) on 2026-12-18, together 46, 3, 21 and
  1 in Canada. Their links come from the SimplifyJobs lists, so they pass the rules; they are
  listed under `ignored_boards` in `config/discovery.yaml` instead (PLAN §1.1).
- `telecommuting` says only whether a job is remote. False covers on-site and hybrid, so the
  stored workplace type is `remote` or not stated, never `onsite` or `hybrid`.
- Dates have no time of day. `published_on` is stored as midnight UTC, so show it as a UTC
  date: in Toronto time it would fall on the evening before.
- Each place is structured (city, region, country), so the location text is written from it,
  one "City, Region, Country" per place, such as `Toronto, Ontario, Canada`.
- The top-level `city`, `state` and `country` describe only the first place; they are read
  only when `locations` is empty.
- `/j/{shortcode}` links don't name the company, so discovery can't read a board from them.
  Paste the company's page (`apply.workable.com/{subdomain}/`) instead.
- Size: Genetec 1.35 MB with descriptions (105 KB without); Mila 14 entries, 161 KB.

## Rules that follow

- **Board exists?** HTTP 404 means the board doesn't exist, for all four sources. HTTP 200
  means it exists, even when the job list is empty.
- **Status before body.** Look at the status code first, and parse JSON only after a 200.
- **One request per company per hour** gets descriptions, and pay where the source has it,
  for all four sources.
- **One job, one entry.** If a source lists a job more than once (Workable: once for each
  place), the connector joins the entries, so the loader sees each ID once.
- **Pay units differ.** Greenhouse uses cents; Lever and Ashby use whole units. Normalise
  before comparing. Workable has no pay.
- **"No pay" comes in three forms:** a missing key (Lever), null (Ashby summaries) and an
  empty list (Greenhouse). Treat them all as "no pay".
- **On-target earnings are not base salary.** Keep the Greenhouse range `title` so the two
  can be told apart.

## Workday career sites: not fetched (terms check, 2026-12-04)

PLAN Phase 3 asked for Workday's terms and behaviour to be checked before building a
connector. Result: **TechJobRadar sends no request to Workday.** Its Workday postings come
from the SimplifyJobs lists instead (below, and source `simplify`).

**Terms.** Workday's Online Terms of Service
(<https://www.workday.com/en-us/legal/site-terms.html>, "Last Updated: 08/13/2026"),
Section 2, Prohibited Conduct, forbid:
- "Use any data mining, robots or similar data gathering or extraction methods designed to
  scrape or extract data from our Sites;"
- "Develop or use any applications that interact with our Sites without our prior written
  consent;"
- "Bypass or ignore instructions contained in our robots.txt file".

"Sites" means www.workday.com and its pages, pages that "directly reference these Terms", the
Community and the Workday APIs. `myworkdayjobs.com` isn't named, so whether the terms bind
career-site visitors is unclear; each employer may add its own terms too. The plain reading
is that Workday doesn't allow automated extraction without written consent, and hard rule 5
says to respect each source's terms.

**How the career sites answer** (one request each, by hand):
- No official public job API. The career page (`{tenant}.wdN.myworkdayjobs.com/{site}`) is a
  ~7 KB JavaScript shell. Third-party scrapers describe the jobs coming from an undocumented
  `POST /wday/cxs/{tenant}/{site}/jobs` (body `appliedFacets`, `limit` at most 20, `offset`,
  `searchText`) plus one GET per job for details. Not tried.
- `nvidia.wd5.myworkdayjobs.com/robots.txt`: `Allow: /NVIDIAExternalCareerSite/`, a
  `siteMap.xml` with 100 job links (URL only).
- `td.wd3.myworkdayjobs.com/robots.txt`: HTTP 429 with a "Security Check" page. Bot
  protection, before any job request.

## Job-board APIs looked at, not used (Step 10, 2026-12-17)

Step 10 checked each candidate's official docs, terms and robots.txt before building
anything (hard rule 5), then counted its boards in the SimplifyJobs lists (cached
2026-11-30). Only Workable passed (section above): 241 boards, 27 of them ever with a
posting in Canada, 11 with one open.

| ATS | Why not | Boards in the lists | Ever with a posting in Canada |
|---|---|---|---|
| SmartRecruiters | robots.txt allows only LinkedIn's crawler | 221 | 23 (4 open, mostly Ubisoft) |
| Recruitee | a per-company token from 2027-02-10 | 6 | 2 |
| Breezy HR | no documented public feed | 9 | 1 |
| Personio | allowed, but no boards in the lists | 0 | 0 |
| BambooHR | needs a key; its terms forbid scraping | 112 | 36 (25 open) |
| JazzHR | needs a key | 191 | 15 |

- **SmartRecruiters.** The Posting API (`GET https://api.smartrecruiters.com/v1/companies/{id}/postings`)
  is documented as letting "our customers" build their own career sites.
  `api.smartrecruiters.com/robots.txt` says `User-agent: LinkedInBot` / `Allow: /v1/companies/`,
  then `User-agent: *` / `Disallow: /`: every other client is asked to stay out. As with
  Workday, robots.txt counts as part of a source's terms, so it isn't fetched.
  SmartRecruiters belongs to SAP, whose API Policy (v.4.2026a, §2.2) prohibits API use for
  "competitive analysis" or outside the documented use, and "scraping, harvesting, or
  systematic and/or large-scale data extraction or replication"; whether that policy covers
  SmartRecruiters' APIs wasn't confirmed. It would also have been weaker data: the list has no
  description or pay, and an unknown company returns 200 with `totalFound: 0`, not a 404.
  Discovery reports its links as a system we don't fetch, and its postings in the SimplifyJobs
  lists are loaded through `simplify` (below).
- **Recruitee.** Its docs say every call to the careers-site API must carry a token from
  10 February 2027 ("Deadline for introducing the token to calls is 10 February 2027"), sent as
  `X-Careers-Sites-Token`. Each company makes its own, and calls without one get 401. It would
  stop working two months after it was built.
- **Breezy HR.** Every documented endpoint (`https://api.breezy.hr/v3`) needs a personal access
  token. The `/json` feed some career sites use isn't documented.
- **Personio.** A documented public XML feed (`https://{company}.jobs.personio.de/xml?language=en`),
  but its customers are mostly European, and none of its boards are in the lists.
- **BambooHR.** The job openings endpoint needs an API key, and the Developer Terms (§12)
  forbid users to "scrape or crawl BambooHR interfaces or content without BambooHR's prior
  written consent". The most Canadian postings of any ATS left out.
- **JazzHR.** Only an API with a key; no documented public feed.

None of these is ever sent a request. Their postings that the SimplifyJobs lists carry are
loaded all the same, through source `simplify` (next section; since 2026-12-18).

## SimplifyJobs as a job source (`simplify`, Step 7)

The two SimplifyJobs lists are also loaded as a source, for their postings on job-board
systems we don't fetch directly: Workday since Step 7, and since 2026-12-18 every other system
`techjobradar/discovery/links.py` recognises, such as SmartRecruiters, iCIMS, Oracle, UKG and
BambooHR (PLAN.md, "Other systems through SimplifyJobs"). No request goes to those systems.

- One board per list. The watchlist token is the repo name (`New-Grad-Positions`,
  `Summer2027-Internships`); the request is the `listings.json` URL in the next section. The
  internship repo is renamed every year: rename the board then, as `docs/runbook.md` says
  (not just the token, which would make a new board).
- Kept: postings with `active` and `is_visible` true whose `url` is on a system we recognise
  but don't fetch (`UNSUPPORTED_HOSTS` and `UNSUPPORTED_DOMAINS` in `links.py`, including the
  regional Greenhouse and Lever instances), and since 2026-12-20 SuccessFactors job pages on a
  company's own domain (below). Left out:
  - postings on Greenhouse, Lever, Ashby and Workable: those boards are fetched directly, so
    they would be loaded twice;
  - other links to a company's own site (amazon.jobs, stripe.com) or to no system we know.
    Such a site may front a board we fetch, as stripe.com fronts Stripe's Greenhouse board. On
    2026-12-19: 1,761 open postings, 60 of them in Canada (1,941 and 78 on 2026-12-18, before
    the SuccessFactors pages were kept).

  So each posting comes from one place. When a system becomes supported, its hosts move to
  `SUPPORTED_HOSTS` and the lists stop loading it with no other change
  (`docs/adding-a-source.md`).
- SuccessFactors job pages on a company's own domain (since 2026-12-20). SAP SuccessFactors'
  career sites (Career Site Builder) usually run on the company's domain, such as
  `jobs.scotiabank.com` or `careers.celestica.com`, so the host can't name the system, but
  every job page has the path `/job/<location and title>/<numeric id>/`, sometimes after a
  brand part (`careers.ey.com/ey/job/…`). SAP's knowledge base shows the form
  ([KBA 2226460](https://userapps.support.sap.com/sap/support/knowledge/en/2226460)) and says
  the URL format is fixed ([KBA 3110439](https://userapps.support.sap.com/sap/support/knowledge/en/3110439)).
  `SUCCESSFACTORS_JOB_PAGE` in `links.py` matches that path, with an id of six digits or more.
  - Why it can't load a posting twice: the page is SuccessFactors' own, not a front for a
    Greenhouse, Lever, Ashby or Workable board. Supported hosts are read first, so their links
    never match.
  - Checked against the lists on 2026-12-19: they labelled 1,274 links `ats=successfactors`,
    and all of them have this path; only 8 other links have it (EY and Dover, both on
    SuccessFactors). The label alone isn't used: it is undocumented and misses EY.
  - On the 2026-12-19 lists this adds 220 open postings from 42 career sites, 24 of them in
    Canada, and 8 of those match my alert rules (Celestica, Scotiabank, L3Harris). Every
    posting kept before is still kept.

  So each posting comes from one place. When a system becomes supported, its hosts move to
  `SUPPORTED_HOSTS` and the lists stop loading it with no other change
  (`docs/adding-a-source.md`).
- Each posting keeps its employer (`company_name`) in `core.jobs.company_name`, since one board
  holds many employers.
- Size on 2026-12-18, open and shown: 4,346 postings (new grad 1,578, intern 2,768).
  - Workday: 2,507, of them 193 in Canada.
  - The other 26 systems: 1,839, of them 162 in Canada.
  - Largest: Oracle 444, iCIMS 287, SmartRecruiters 172, UKG 147.
  - Most in Canada: Recruitee 34 (mostly Huawei Canada), BambooHR 26, Eightfold 19, iCIMS 15.
- Polled hourly with the other boards: the file is on GitHub, not on any of those systems.
- Format check (the file has no documented schema). Every posting must have the fields we
  read with the right type: `id`, `title`, `url`, `company_name` (text), `locations` (list),
  `active`, `is_visible` (true/false), `date_posted` (Unix seconds).
  - A field bad in more than half the postings is a format change: the fetch fails, nothing
    closes, and the run exits with 1 (alarm `tjr-run-needs-a-look`).
  - A field bad in fewer is a few broken rows (anyone can contribute to the list): those
    postings are left out, and a warning names the field and how many postings it spoils.
  - A list that suddenly has no kept postings at all is a suspicious empty (alarm
    `tjr-suspicious-empty`).

## Seed sources for discovery

These are lists of companies or job links, not job-board APIs. Discovery reads them to find
boards, then probes each board with the connectors above (PLAN §1.1). Checked by hand on
2026-11-29; samples are in `data/samples/` (gitignored).

| | SimplifyJobs lists (GitHub) | yc-oss |
|---|---|---|
| What it is | Two crowd-sourced lists of tech postings, updated daily: new grad and internships | An unofficial copy of the YC company directory, updated daily |
| Request | `GET https://raw.githubusercontent.com/SimplifyJobs/{repo}/dev/.github/scripts/listings.json` | `GET https://yc-oss.github.io/api/companies/hiring.json` |
| Size (2026-11-29) | New grad: 18,268 postings, 12.6 MB. Intern: 17,640 postings, 13.2 MB | 1,477 hiring companies, 2.6 MB |
| What we use | `url` (names the ATS board), `company_name`, `locations` | `name`, `regions`, `all_locations` |
| Job links? | Yes | No: names and websites only |
| Unchanged since last time? | Send `If-None-Match` with the last `ETag`: 304, empty body | Same (it also sends `Last-Modified`) |
| Licence | None | None |

### SimplifyJobs lists

Repos: <https://github.com/SimplifyJobs/New-Grad-Positions> and
<https://github.com/SimplifyJobs/Summer2027-Internships>.

**Endpoint**
- The data file is `.github/scripts/listings.json` on the default branch, `dev`. The README
  tables are generated from it.
- The URLs are set in `config/discovery.yaml` under `simplify_lists`. The latest download of
  each list is kept in `data/discovery/lists/<name>.json.gz`.
- The internship repo is renamed every year. `Summer2026-Internships` now redirects to
  `Summer2027-Internships`, and the old raw URL still returns 200, but use the current name.

**Fields** (per posting)
- `id`, `company_name`, `title`, `url` (the posting on the company's ATS), `locations[]`,
  `active`, `is_visible`, `date_posted` and `date_updated` (Unix seconds), `category`,
  `sponsorship`, `degrees[]`, `source`. The internship list adds `terms[]`.
- `company_url` is a simplify.jobs page, not the company's own site.

**What it holds** (new grad / intern)
- Closed postings stay in the file: 3,165 / 5,296 are `active`. A closed posting's link still
  names a board, so every posting is a usable seed; the probe decides if the board is live.
- Links by system: Workday 8,251 / 8,142; Greenhouse 1,472 / 1,517; Ashby 861 / 879;
  Lever 533 / 453; SmartRecruiters 581 / 513; Workable 354 / 167; other 6,206 / 5,933.
- Both lists together name 1,861 distinct Greenhouse, Lever and Ashby boards (813 / 314 / 722
  not found in Step 2). With one known token per board, probing them all takes about one
  request each.
- Postings in Canada (rough check with the Step 2 Canada words): Workday 485 / 1,446, versus
  160 / 278 for Greenhouse, Lever and Ashby together. **Workday is the biggest gap for
  Canadian roles.**

**Quirks**
- Hosts the link parser doesn't know yet: Greenhouse's regional boards
  (`job-boards.eu.greenhouse.io`: 149 links; `boards.eu.greenhouse.io`: 3;
  `job-boards.anz.greenhouse.io`: 1) and Workday's second domain `wdN.myworkdaysite.com`
  (267 links).

**Terms**
- No licence file, so the authors keep all rights to the list. We read it to find board
  links and, since Step 7, to load its Workday postings' facts (title, employer, location,
  link) for my own job search. We never republish the list, and the app shows only title,
  company, location and a link to the original posting (hard rule 6).

### yc-oss

Repo and docs: <https://github.com/yc-oss/api> (README).

**Endpoint**
- `hiring.json` holds companies currently hiring; `all.json` holds all 6,408 launched
  companies. There are also `meta.json`, one file per batch, and a daily change log at
  `changes/latest.json`.
- A daily GitHub Actions job builds it from the YC website's Algolia search index. It "only
  includes publicly launched companies".

**Fields** (per company)
- `id`, `name`, `slug`, `former_names`, `website`, `one_liner`, `all_locations` (text such as
  `Toronto, ON, Canada; Remote`), `regions[]`, `isHiring`, `status`, `team_size`, `batch`,
  `industries`, `tags`, and `url` (the company's YC page).

**Quirks**
- No job or ATS links, so every YC seed is name-only and discovery has to guess the token.
- The region `America / Canada` (1,227 hiring companies) means North America, not Canada.
  Only 33 hiring companies list the region `Canada`; 747 list `Canada` or `Remote`.

**Terms**
- No licence file, and the API is unofficial. We use only company names as seeds.

### Hand-picked links (`config/seed_links.txt`)

A personal, gitignored file of job-board links, one per line (format and rules in
`config/seed_links.example.txt`). It was first filled on 2026-11-29 from 21 web searches
limited to each ATS's job-board domain, one per Canadian place: Toronto, Vancouver,
Montreal, Waterloo, Ottawa, Calgary and "Remote Canada". They found 126 boards; 70 of them
were in neither the watchlist nor the SimplifyJobs lists. Search engines don't allow
automated searching, so this stays a by-hand source.

### Boards approved already (`config/watchlist.auto.yaml`)

The boards discovery approved on earlier runs are seeds too, read last. Each is judged
again on every run, so it stays tracked while it passes the rules, even after every other
source stops naming it. Each seed links to its board, so the board's earlier probes are
reused, and it is probed again every 30 days like any seed. A board that only this source
names is listed under the group `watchlist-auto` in the candidates file.

Added on 2026-12-18. SimplifyJobs removes companies from its lists, open and closed
postings alike. Discovery used to write `watchlist.auto.yaml` from that run's seeds alone, so
six approved boards left the watchlist without a word: CRA, Versapay, Very Good Security,
Socure, SQA Services and Locus Robotics. Several had postings in Canada (DEVLOG).

### Looked at, not used

- **Canada-only lists on GitHub** (for example `Francklin9999/canada-internship`,
  `hanzili/canada_sde_junior_new_grad_position`, `zapplyjobs/Canada-Internships-2027`):
  Markdown only, with no data file. In `Francklin9999/canada-internship`'s `NEW_GRAD.md`,
  most links went to Workday (153), Oracle, SmartRecruiters, UltiPro and Dayforce; only 21
  were Greenhouse and 11 Lever.

### Rules that follow

- **Every posting is a seed.** Take the board from every link, open or closed, and keep each
  (source, token) once.
- **The lists aren't a full history.** A company can disappear from them, so an approved
  board stays a seed through `watchlist.auto.yaml`.
- **Download only when changed.** Keep the last `ETag` and send `If-None-Match`; a 304 means
  nothing to do.
- **yc-oss seeds are name-only.** Filter them to Canada first, because each one costs several
  guessed probes.

## Not verified yet

- Whether Greenhouse returns `pay_input_ranges` without `pay_transparency=true`. We always
  send it.
- What an existing board with no open jobs returns. Expected: 200 with an empty list.
- Whether Ashby's public API ever returns unlisted jobs (`isListed: false`). The sample had
  none.
- How Greenhouse, Lever and Ashby signal rate limiting: status 429? `Retry-After` in seconds
  or as a date? (Workable: 429 with `Retry-After: 0`, see its section.)
- Which API host serves Greenhouse's regional boards (`job-boards.eu.greenhouse.io`). Until it
  is checked, discovery reports them as unsupported, like Lever's EU instance.
- What rate limit `raw.githubusercontent.com` applies to downloads without a GitHub token.
- How the Ashby API takes a board name with a space in it, such as
  `jobs.ashbyhq.com/Dominion%20Dynamics` (found by search). The link reader doesn't accept
  such names yet.
- The size of Workable's longer rate-limit window, and what a location with `hidden: true`
  means. None was seen; every place is used for now.
- Rippling (179 boards in the lists, 23 ever in Canada, 2 open): its terms and API weren't
  checked in Step 10.

## How to re-check

1. Run `make api-samples` from the project folder. It calls each list API once for a real
   board and once for a missing one, with `TJR_CONTACT_EMAIL` from `.env` in the User-Agent,
   and saves the raw responses to `data/samples/` (gitignored).
2. Compare the responses with this file, for example with
   `jq '.jobs[0] | keys' data/samples/greenhouse-discord.json`.
3. Update this file, and refresh `tests/fixtures/` if a response's shape changed
   (see `tests/fixtures/README.md`).
4. For the seed sources, download each file from the table above into its own folder under
   `data/samples/`, then check the fields, for example with
   `jq -c '[.[] | keys] | add | unique' data/samples/simplify-newgrad/listings.json`.
