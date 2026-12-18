---
name: add-source
description: Add a new job-board API (an ATS such as Workable) to TechJobRadar, or decide not to. Checks the source's docs, terms and robots.txt first, then builds the connector, link recognition, normalisation, tests and docs, following docs/adding-a-source.md. Use when the user asks to add, onboard or evaluate a job source.
---

# Add a job-board source

Follow `docs/adding-a-source.md` step by step; it is the source of truth. This skill adds how
to work through it with the user.

## Before any code

1. Start in plan mode (CLAUDE.md). List the steps and files, and wait for approval.
2. Do step 0 of the guide for every candidate: official docs, terms or API policy, robots.txt
   of the API host, and value (boards in the SimplifyJobs lists with postings in Canada).
   Quote the clauses that decide. Use a generic User-Agent, never the user's email.
3. If the terms, robots.txt or a required key rule a source out, don't build it: tell the user
   why, in one line per source, and record it in `docs/sources.md` under "Job-board APIs
   looked at, not used".
4. Ask before anything that costs money or adds a dependency, with the cost.

## Building

- Core logic in small steps (links; connector; normalisation; discovery), each explained and
  confirmed before the next. Routine work (docs, real run) in one chunk.
- Never change `connectors/base.py`, the loader, alerts, the API or the mart views for one
  source. If a change seems needed, it is probably a hidden assumption: make it general in the
  per-source code instead (Step 10 moved the job id into each reader for this reason).
- Real responses only: `make api-samples`, then trimmed fixtures with placeholder
  descriptions.
- Rule 2: a test that loading the same file twice leaves identical tables.
- Find the source's rate limit before the first `make discover`, and give it a slower pace in
  `SLOWER_ATS` (`discovery/probe.py`) if it needs one. A run stops asking an ATS after its
  first 429 (`Throttle.rest`); wait at least 10 minutes before the next run.
- Ask the user whether names are guessed on the source, or its boards come from links only
  (`LINKS_ONLY`); recommend links only when guesses find empty boards or the limit is tight.

## Finishing

- `make test`, `make lint`, `make web-check` if the frontend changed.
- Real run: `make discover`, `make fetch`, `make load`, `make alert-preview`; record the numbers
  (boards found, fetch time, postings loaded, reconciliation).
- AWS (`make deploy`, the migration, `make upload-config`) only after asking, command by
  command.
- Update every doc the guide lists, and add a DEVLOG entry for any real bug found on the way.
