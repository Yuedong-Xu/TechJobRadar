# DEVLOG

Real problems hit while building TechJobRadar, newest first. Each entry records:

- **Symptom:** what we saw.
- **Cause:** why it happened.
- **Fix:** what changed.
- **How it was found:** the check, test or review that caught it.
- **AI-written code involved?** Yes or no, and how.

---

## 2026-12-18: Discovery dropped six approved boards when SimplifyJobs removed their companies

- **Symptom:** the Health page showed five boards as stale, and a sixth an hour later: Charles River Associates (CRA), Versapay, Very Good Security, Socure, SQA Services and Locus Robotics.
  - None had been fetched since the 18:00 UTC run. The fetch went from 412 boards at 18:00 to 452 at 19:00: 46 added, 6 gone.
  - When they were approved (2026-11-30), Versapay had 12 postings in Canada, Very Good Security 7 and CRA 9. New postings on them would no longer reach my phone.
- **Cause:**
  - `make discover` wrote `config/watchlist.auto.yaml` from the seeds of that run alone. All six boards were found on 2026-11-30 through links in the SimplifyJobs lists.
  - SimplifyJobs has since removed those companies' entries, open and closed alike. So Step 10's discovery run (2026-12-18 17:35 UTC) had no seed for them and left them out of the file without a word.
  - The upload before the 19:00 UTC run then took them off the hourly fetch. Their 268 postings stayed open, since a board that isn't fetched closes nothing.
  - Reading the code turned up a second way to lose a board. A probe that failed (a 5xx, or an ATS resting after a 429) found no board, so the board fell out of the file for that run too. 369 of the 415 approved boards were last probed on 2026-11-30, so all of them come due on the first run after 2026-12-30.
- **Fix:**
  - The auto watchlist is read back as the lowest-priority seed source, so an approved board is judged again on every run and stays while it passes the rules. It leaves only in three cases: a complete probe finds no postings in Canada or no board, it is ignored, or it moves to `config/watchlist.yaml`.
  - A probe in which a request failed no longer replaces the seed's last complete probe (`load_last_complete`), so a failed check changes no verdict. The seed is still listed under `check_again`, and the run still exits with 1.
  - The six boards had already left the file, so the new source couldn't see them. Their six lines were put back from a copy of the file made before Step 10's run, and `make discover` judged them again from their probes of 2026-11-30, with no new request. All six pass, so 422 boards are approved by rule (the 422nd is FLO EV Charging, newly found). After `make upload-config` (21:42 UTC), the 22:00 UTC run fetched all six again, and Health showed no stale board.
- **How it was found:**
  - The post-deploy check of the change that loads every system we don't fetch from the SimplifyJobs lists. Health's counts went from `stale: 0` to `stale: 5`.
  - The stale boards were last fetched at 18:03–18:07 UTC, before that deploy, so the deploy wasn't the cause.
  - Three comparisons found the cause: the fetch logs' board count per run, the auto watchlist before and after Step 10's discovery, and the cached lists, from which the six companies were gone.
- **AI-written code involved?** Yes.
  - Claude Code wrote the code that writes the auto watchlist (commit 691c7f8, 2026-11-29), assuming seed sources only grow. No test covered a seed that disappears.
  - Each run's candidates file listed only what was found, so nothing pointed at the boards that were no longer there.
  - The lesson: a file rebuilt from its inputs forgets whatever leaves them, so a decision meant to last, such as an approval, has to be one of the inputs.

---

## 2026-12-18: Workable's 429s were retried at once, because they said "Retry-After: 0"

- **Symptom:** the first `make discover` with Workable printed `Retrying https://apply.workable.com/... in 0.0 s after HTTP 429` three times per request, and from the 19th seed on, every Workable probe failed with HTTP 429. One request by hand a minute later still got 429.
- **Cause:** two things together. Discovery spaced requests to each ATS one second apart, and Workable's public endpoint (behind Cloudflare) allows less: it answered 429 after about 25 guesses at one every 2 to 3 seconds. And the HTTP client obeyed `Retry-After` exactly. Workable's 429s say `Retry-After: 0`, so the client retried at once, three times per request, while the limit still held, and so kept it in force.
- **Fix:** `get_with_retries` treats `Retry-After` as the least it waits, never less than its own backoff with jitter (0.5 to 1 s, then 1 to 2, then 2 to 4). Discover and fetch leave 5 seconds between two Workable requests (`SLOWER_ATS` in `discovery/probe.py`), after one request every 4 seconds for 4 minutes (60 requests) got no 429. That wasn't enough: the next run, started right after the 60, got 429 within its first few Workable requests, so the limit also counts a longer window. So, too: an ATS that still answers 429 after the retries is asked nothing more in that run (`Throttle.rest`, in discover and fetch; the skipped seeds are probed next run, the skipped boards fetched next hour), and names are no longer guessed on Workable (`LINKS_ONLY`; 10 of 18 guesses had found empty accounts). Both runs were stopped at once; their failed probes are probed again on the next run, since a probe with an error is never reused.
- **How it was found:** watching the first real run's output. One request with curl then showed `HTTP/2 429`, `retry-after: 0`, `server: cloudflare`; the limit lifted about 4 minutes after the last request.
- **AI-written code involved?** Yes. Claude Code wrote the client's `Retry-After` handling (2026-11-28) and kept one pace for every ATS without measuring Workable's limit before the first bulk run. The lesson: a server's `Retry-After` is a floor, not a promise; and a few slow requests to measure a new source's limit come before any bulk run.

---

## 2026-12-18: The hand-written check crashed on RDS once it returned a median

- **Symptom:** after deploying Step 9, `aws lambda invoke --function-name techjobradar-api --payload '{"check_counts": true}'` returned `TypeError: Object of type Decimal is not JSON serializable` instead of the checks. The site itself was fine.
- **Cause:** Step 9 added `intern_pay_ontario` to `sql/check_counts.sql`, the first check returning a PostgreSQL `numeric` (a median). psycopg returns `numeric` as Python's `Decimal`, which `json.dumps` refuses. The per-check log lines used `default=str`; the handler's last line (`_finished`) and Lambda's own serialization of the return value didn't.
- **Fix:** `run_checks()` turns every `Decimal` into a float, so whatever runs the checks gets JSON-ready rows.
- **How it was found:** the post-deploy check on AWS, the step that compares the live page with RDS. The tests had passed because their check test ran on an empty database, where the median is NULL, not a `Decimal`. A new test runs the check with paid internships and `json.dumps` the result; it fails on the old code with the same error.
- **AI-written code involved?** Yes. Claude Code added the pay check without noticing it was the first to return `numeric`, and tested the handler only on an empty database. The lesson: test a data path with data in it; an empty table hides the types real rows bring.

---

## 2026-12-17: The hand-written check returned its regions in a different order on real data

- **Symptom:** `make check-counts` on the local database (42,537 postings) listed the regions as Unknown, Ontario, Outside Canada, Rest of Canada, Remote for Canada, not in the order of the page. The test comparing the check with `/api/market` had passed on its small test database.
- **Cause:** `sql/check_counts.sql` built the regions and workplace types from five and four `SELECT ... UNION ALL` branches with no `ORDER BY`. SQL promises no row order without `ORDER BY`, not even for `UNION ALL`: on a few rows PostgreSQL happened to return them in written order, on 42,000 rows its plan returned them differently.
- **Fix:** both queries wrap the union in a subquery and sort it with `ORDER BY array_position(ARRAY[...], region)`, the page's fixed order.
- **How it was found:** running the check on real data before calling it done, as B3's local "done when" (API numbers = hand-written query); the eye caught the order before the comparison script did.
- **AI-written code involved?** Yes. Claude Code wrote the union without an `ORDER BY`, and the test passed by luck. The lesson: a test on a handful of rows can pass on behaviour SQL never promised; run the real data through at least once.

---

## 2026-12-05: One empty job board sent about 60 alarm emails in a day

- **Symptom:** from 00:05 Toronto time, `tjr-suspicious-empty` and `tjr-run-needs-a-look` emailed ALARM and then OK every hour, and `tjr-no-load-3h` stayed in ALARM, although every run loaded all 411 boards and the database kept updating.
- **Cause:** a real event met two alarm design mistakes.
  - The event: Nasdaq's Greenhouse board went from 18 postings to 0 (HTTP 200). The loader treated it as a suspicious empty, as designed: nothing closed, and load exited with 1 for the next 24 hours.
  - 5-minute alarm periods for hourly data: each run at :06 turned the alarms to ALARM, and the next quiet 5 minutes, counted as not breaching, turned them back to OK. Recovery emails doubled the count.
  - The silence alarm counted loads with exit code 0 only. Exit code 1 means "finished, but something needs a look", so a run with one suspicious board looked like no run at all.
- **Fix:** hourly periods, looking at the last 2 or 3 hours, so an alarm stays in ALARM while an event repeats; needs-a-look fires on 2 of the last 3 hours; no recovery emails; the silence alarm counts every finished load (`LoadsFinished`). One incident is now one email. Only `aws/create-alarms.sh` changed, so the Lambdas kept running the same version.
- **How it was found:** the first day of the 3-day unattended run, from the inbox. Diagnosed with read-only CLI: exit codes per run, load's "Needs a look" lines, Nasdaq's fetch results, and one request to its public board.
- **AI-written code involved?** Yes. Claude Code designed the alarms and chose 5-minute periods without matching them to the hourly runs, and used exit code 0 to mean "a load happened". The lessons: an alarm's period should match how often its data arrives, and an exit code that means two things ("failed" or "needs a look") needs care downstream.

---

## 2026-12-02: Two alert runs in the same second clashed in the outbox

- **Symptom:** after the switch to the outbox, `test_only_postings_not_sent_yet_are_sent` failed: the second `make alert` sent nothing.
- **Cause:**
  - Outbox items were named `<run_id>-<part>`, and a run id counts whole seconds (`20261202T150000Z`).
  - The test's two runs started in the same second, so the second run's first message was also `...-001`. `put` refused the used name, and the transaction rolled back.
  - Nothing was lost: the postings stayed pending for the next run. But a clock-based name was assumed to be unique, and it wasn't.
- **Fix:** names end with the message's first job_id (`<run_id>-<part>-<job_id>`). Two runs never queue the same posting (the primary key of `ops.alerts_sent`), so their names differ. A new test queues twice under one run id.
- **How it was found:** the existing alert tests, run right after the change. They run fast enough to share a second.
- **AI-written code involved?** Yes. Claude Code designed the names. The lesson: base uniqueness on what the database guarantees, not on the clock.

---

## 2026-11-30: A test assumed job_id has no gaps

- **Symptom:** an alert test expected the second posting it loaded to have job_id 2. It had 3.
- **Cause:**
  - `INSERT ... ON CONFLICT DO UPDATE` takes the next identity number before it finds the conflict. The number stays used even when the row ends as an update.
  - Every load upserts every posting it sees, so `core.jobs.job_id` skips numbers.
  - Sequences ignore transactions on purpose, so concurrent inserts never wait for each other.
- **Fix:** the tests identify postings by their id on the board (`source_job_id`). No product code relied on job_id being without gaps.
- **How it was found:** the failing test, then a demo on a temporary table: insert 'a', upsert 'a' again (an update), insert 'b'. 'b' got id 3.
- **AI-written code involved?** Yes. Claude Code wrote the test and its assumption. The lesson: a surrogate key names a row; it is not a counter.

---

## 2026-11-30: A reserved logging key would have crashed the first real alert

- **Symptom:** none yet. While writing the alert-log test, Claude Code noticed its own call `logger.info("alert sent", extra={"message": number, ...})`.
- **Cause:**
  - `message` is an attribute of every log record, so logging raises `KeyError: "Attempt to overwrite 'message' in LogRecord"`.
  - The error happens only when the record is built, that is, when INFO is enabled. A script at the default WARNING level ran the call without error.
  - Our JSON logs enable INFO (`ops/logs.py`), so the first real alert would have crashed.
- **Fix:** the key is now `part`. The alert-log test reads `part` and `postings` from the real JSON log, so the call runs at INFO in the tests.
- **How it was found:** reading the code while writing the test, then reproducing it: no error at WARNING, `KeyError` at INFO.
- **AI-written code involved?** Yes. Claude Code wrote the call. The lesson: code that runs only at some log level is still code; test it at the level the real run uses.

---

## 2026-11-30: The Telegram bot token would have been written to the JSON logs

- **Symptom:** none, because it was caught while planning Step 5. The fetch logs held 444 lines from the `httpx` logger, such as `HTTP Request: GET https://api.lever.co/v0/postings/eqbank?mode=json "HTTP/1.1 200 OK"`.
- **Cause:**
  - httpx logs the URL of every request at INFO.
  - `json_logging` (`ops/logs.py`) sets the root logger to INFO, so those lines reach our files.
  - Telegram's Bot API puts the token in the URL path (`/bot<token>/sendMessage`).
- **Fix:** `techjobradar/alerts/telegram.py`
  - quiets the httpx logger during each call;
  - keeps URLs out of its error messages: `raise ... from None` hides httpx's own exception, which holds the URL;
  - keeps the token out of `repr`.

  Tests check that neither the alert log nor any error holds the token. With the logger guard removed, the log test fails and shows the token in the captured line.
- **How it was found:** reading `data/logs/fetch-*.jsonl` before designing the Telegram client.
- **AI-written code involved?** Partly. Claude Code wrote `json_logging` in Step 2, and enabling INFO there is what lets the httpx lines through. The lesson: a secret in a URL goes wherever the URL is logged.

---

## 2026-11-29: Tests wrote their probe history into the real data folder

- **Symptom:** after adding resumable discovery, one end-to-end test failed: "Nobody" was never probed, because the run said it had been probed already.
- **Cause:** `run_discover` took the probe-history path as a separate argument with a default of the real `data/discovery/probed.jsonl`. The end-to-end tests passed temporary folders for everything else but not for this, so the first test appended its fake probes to the real file and the next test read them back.
- **Fix:** removed the separate arguments. The probe history and the list downloads now live inside `out_dir` (`out_dir/probed.jsonl`, `out_dir/lists/`), which every test already sets to a temporary folder; the defaults still point at `data/discovery/`. The three leaked test records were deleted after checking the file held nothing else.
- **How it was found:** the failing test, then reading the real `probed.jsonl` (three records named Acme, Nobody and Beta, written minutes earlier).
- **AI-written code involved?** Yes. Claude Code wrote the original argument and default. The lesson: derive every place a command writes from one folder the caller chooses, so a test can't forget one.

---

## 2026-11-24: Local PostgreSQL port was open to the whole network

- **Symptom:** `docker compose config` showed port 5432 published with no `host_ip`, so the database would listen on every network interface, not only on this laptop.
- **Cause:** Docker publishes ports on all interfaces (0.0.0.0) by default, and the first `docker-compose.yml` used `"5432:5432"`. On shared Wi-Fi, anyone on the same network could have reached a database whose password is a simple local placeholder.
- **Fix:** Bind to localhost only with `"127.0.0.1:5432:5432"`. `docker compose ps` now shows `127.0.0.1:5432->5432/tcp`.
- **How it was found:** Reading the rendered config (`docker compose config`) before the first start-up. The database had not been started, so nothing was exposed.
- **AI-written code involved?** Yes. Claude Code wrote the original port mapping, then caught the problem while explaining the rendered config.
