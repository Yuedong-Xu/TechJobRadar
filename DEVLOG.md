# DEVLOG

Real problems hit while building TechJobRadar, newest first. Each entry records:

- **Symptom:** what we saw.
- **Cause:** why it happened.
- **Fix:** what changed.
- **How it was found:** the check, test or review that caught it.
- **AI-written code involved?** Yes or no, and how.

---

## 2026-11-24: Local PostgreSQL port was open to the whole network

- **Symptom:** `docker compose config` showed port 5432 published with no `host_ip`, so the database would listen on every network interface, not only on this laptop.
- **Cause:** Docker publishes ports on all interfaces (0.0.0.0) by default, and the first `docker-compose.yml` used `"5432:5432"`. On shared Wi-Fi, anyone on the same network could have reached a database whose password is a simple local placeholder.
- **Fix:** Bind to localhost only with `"127.0.0.1:5432:5432"`. `docker compose ps` now shows `127.0.0.1:5432->5432/tcp`.
- **How it was found:** Reading the rendered config (`docker compose config`) before the first start-up. The database had not been started, so nothing was exposed.
- **AI-written code involved?** Yes. Claude Code wrote the original port mapping, then caught the problem while explaining the rendered config.
