# DEVLOG

Real problems hit while building TechJobRadar, newest first. Each entry records:

- **Symptom:** what we saw.
- **Cause:** why it happened.
- **Fix:** what changed.
- **How it was found:** the check, test or review that caught it.
- **AI-written code involved?** Yes or no, and how.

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
