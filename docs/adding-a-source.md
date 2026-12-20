# Adding a source

How to add a job-board API (an ATS) to TechJobRadar, in the order Workable was added in Step 10
(2026-12-17). The design goal: a new source touches only per-source code. The connector base,
the loader, alerts, the API, the `mart` views and the dashboard stay as they are.

Claude Code has the same steps as a skill, `.claude/skills/add-source/`.

## 0. Check before building anything

A source is added only if all of these hold (CLAUDE.md hard rule 5). Write the result in
`docs/sources.md` either way: "Job-board APIs looked at, not used" holds the ones that failed.

- **A documented, public list endpoint.** No key, no account. An undocumented endpoint, or one
  that needs each company's token, doesn't count (Breezy, Recruitee).
- **Terms allow it.** Read the terms of service and any API policy. Look for clauses on
  scraping, automated access, "competitive analysis" or use outside the documented purpose
  (BambooHR's Developer Terms, Workday's site terms).
- **robots.txt allows it** on the API's host, not just the website. It counts as part of the
  terms (SmartRecruiters' API host allows only LinkedIn's crawler).
- **It's worth it.** Count its boards in the SimplifyJobs lists and how many ever had a posting
  in Canada (`data/discovery/lists/`). Personio passed every check and had none. If the
  lists' postings on it are already loaded through `simplify` (it is in `UNSUPPORTED_HOSTS`
  or `UNSUPPORTED_DOMAINS`), a connector adds only the postings the lists leave out.

Use a generic User-Agent for these checks, not the contact email.

## 1. Real samples

- Add the source to `scripts/api_samples.sh`: one request for a real board, one for a
  missing one.
- Run `make api-samples` (it sends `TJR_CONTACT_EMAIL` from `.env`) and read the responses in
  `data/samples/`:
  - where the jobs are, and whether one request returns them all (pagination?);
  - the job's stable ID field (not always `id`: Workable's is `shortcode`);
  - what a missing board returns: status code and body (404 JSON, 404 text, or 200 with an
    empty list, which needs a second signal);
  - dates (time zone? date only?), locations (structured?), remote or workplace type,
    description (HTML? escaped?), pay (units? period?), size;
  - whether a job can appear more than once (Workable lists it once per place).

## 2. Links → boards (`techjobradar/discovery/links.py`)

- `SUPPORTED_HOSTS`: the job site's host → the source name. Remove it from
  `UNSUPPORTED_HOSTS` or `UNSUPPORTED_DOMAINS` if it was there (for SuccessFactors, remove the
  `SUCCESSFACTORS_JOB_PAGE` path rule too). The simplify connector loads
  the SimplifyJobs lists' postings on every unsupported system, so from the next run it
  stops loading this one's: they close on the list boards after two runs, and the new
  boards open them as new rows, so each matching one is alerted once more.
- `BOARD_URLS`: the board page for a token, for the candidates file.
- `NOT_A_BOARD`: first path segments that aren't a company (Workable's `/j/` short links,
  `/api/`).
- Tests: `tests/test_links.py` (supported, not-a-board, roundtrip). `test_probe.py` checks that
  every supported host has a board page and a connector.

## 3. The connector (`techjobradar/connectors/<source>.py`)

- Subclass `Connector`: `source`, `list_url(token)`, `extract_jobs(payload)`. Fetching,
  retries, the status check and classification are in the base class.
- No business logic. `extract_jobs` only finds the jobs, and folds repeated entries into one
  job if the API repeats them. It must not change the payload: the raw file keeps it as it
  came.
- Register it in `ATS_CONNECTORS` (`connectors/__init__.py`) and add the name to `Source` in
  `techjobradar/config.py`.
- Fixtures: trim the real responses into `tests/fixtures/<source>/` (a few jobs, descriptions
  replaced by placeholders: hard rule 6) and note them in `tests/fixtures/README.md`.
- Tests: `tests/test_connectors.py` runs every connector through the same cases (success, 404,
  empty board, bad body, retries) once it is in `SAVED`, `EMPTY_BOARDS` and `EXPECTED_URLS`.

## 4. Normalisation (`techjobradar/normalize/`)

- `postings.py`: a reader returning the same keys as the others (`id`, `title`, `location`,
  `department`, `employment_type`, `workplace_type`, `url`, `posted_at`), registered in
  `_READERS`; a branch in `description_text`.
  - Never guess: a field the source doesn't state stays None (Workable's false
    `telecommuting` can be on-site or hybrid, so the workplace type stays unknown).
  - Dates must have a time zone. A date with no time becomes midnight UTC (`_day`).
- `location.py`: a branch in `job_place` that reads every place the job names, with the
  structured country, region and city if the source has them.
- `pay.py`: a branch in `read_pay` only if the source has structured pay.
- Tests: `tests/test_postings.py` (add the fixture to `FIXTURE_FILES`; one full `Posting`),
  `tests/test_location.py`, and in `tests/test_load.py` "loading the same file twice leaves
  identical tables" (hard rule 2).

## 5. Discovery

- Decide whether names are guessed on the source. If guessed names mostly find empty or wrong
  boards, or the rate limit is tight, take its boards from links only: add it to `LINKS_ONLY`
  (`discovery/probe.py`). Workable is links-only: 10 of 18 names tried were empty accounts.
- Seeds probed by name before a source that names are tried on existed are probed again on
  the next `make discover` (`discovery/progress.py`); nothing to do.
- Pace: discover and fetch leave `SECONDS_BETWEEN_REQUESTS` (1 s) between two requests to
  the same ATS, or the source's gap in `SLOWER_ATS` (`discovery/probe.py`). Find the source's
  limit before the first real run: Workable answered 429 at about one request every 2 to 3
  seconds, took one every 4 seconds for 4 minutes without one, and still limited a run
  5 seconds apart that started right after.
- An ATS that answers 429 after the client's retries is asked nothing more in that run
  (`Throttle.rest`), so a limit costs one board's retries, not one per remaining board.
- A board name hint for the candidates file, if the response has one (`_board_name`).

## 6. Docs and the database

- `docs/sources.md`: a section (endpoint, fields, limits, terms, quirks) and a column in
  "At a glance".
- `docs/data-dictionary.md`, `docs/metrics.md`: the source's values, and what it doesn't state.
- A migration that updates the column comments listing the sources (`0015` for Workable).
- Notes on the dashboard that name sources (Market, "Remote or not?").
- `config/*.example.*`, `README.md`, `CLAUDE.md`, `PLAN.md`.

## 7. Real run, then AWS

1. `make discover`: review the candidates; boards found by link pass the rules on their own.
2. `make fetch`, `make load` (each board's stored open count must match its API count),
   `make alert-preview`, and the local dashboard.
3. Estimate the hourly fetch time against Lambda's 15 minutes (`tjr-fetch-slow` warns at 12).
4. `make deploy`, run the migration, `make upload-config`; watch the next hourly run and the
   Health page.
