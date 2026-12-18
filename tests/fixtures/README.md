# Test fixtures

Real API responses, trimmed for tests. Fetched with `make api-samples` (`scripts/api_samples.sh`):
Greenhouse, Lever and Ashby on 2026-11-29, Workable on 2026-12-17. The full responses stay in
`data/samples/`, which is gitignored.

| File | Request | Contents |
|---|---|---|
| `greenhouse/jobs.json` | `GET https://boards-api.greenhouse.io/v1/boards/discord/jobs?content=true&pay_transparency=true` | 3 of 30 jobs: one with a base salary range, one with an on-target-earnings range, one with no pay range. `meta.total` is set to 3 to match. |
| `greenhouse/not_found.json` | The same request for the board `techjobradar-no-such-board` | The HTTP 404 body, unchanged. |
| `lever/postings.json` | `GET https://api.lever.co/v0/postings/palantir?mode=json` | 3 of 305 postings: one remote, one hybrid, one onsite. None of Palantir's postings has a `salaryRange`. |
| `lever/not_found.json` | The same request for the site `techjobradar-no-such-board` | The HTTP 404 body, unchanged. |
| `ashby/job_board.json` | `GET https://api.ashbyhq.com/posting-api/job-board/linear?includeCompensation=true` | 2 of 30 jobs: one with compensation, one without. |
| `ashby/not_found.txt` | The same request for the board `techjobradar-no-such-board` | The HTTP 404 body, unchanged. It is plain text, not JSON. |
| `workable/widget.json` | `GET https://apply.workable.com/api/v1/widget/accounts/genetec-inc?details=true` | 5 of 157 entries (122 jobs): a job in Montreal, a remote job in Toronto, an internship in London, and one job listed twice (Boston and Hartford), which the connector joins into one. |
| `workable/not_found.txt` | The same request for the account `techjobradar-no-such-board` | The HTTP 404 body, unchanged. It is plain text. |
| `simplify/listings.json` | `GET https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json` (cached copy of 2026-12-04) | 4 of 18,269 postings, unchanged: two open Workday postings (Ottawa and Pennsylvania), one closed Workday posting, and one open posting on Greenhouse's EU instance. The connector keeps the three open ones: Greenhouse's EU instance isn't fetched directly. |
| `simplify/not_found.txt` | The same request for the repo `techjobradar-no-such-board`, 2026-12-04 | The HTTP 404 body, unchanged. It is plain text. |

## What was changed

Job descriptions are replaced with short placeholders, because this project never republishes
job descriptions (CLAUDE.md rule 6). Everything else is exactly as the API returned it.

- Greenhouse: `content` (still HTML-escaped, like the real field) and `pay_input_ranges[].blurb`.
- Lever: `opening`, `openingPlain`, `descriptionBody`, `descriptionBodyPlain`, `description`,
  `descriptionPlain`, `additional`, `additionalPlain`, and the heading and items of each
  `lists` entry.
- Ashby: `descriptionHtml` and `descriptionPlain`.
- Workable: each job's `description`, and the account's own `description` (the company's text).

What each API returns, and where it differs from its docs, is in `docs/sources.md`.
