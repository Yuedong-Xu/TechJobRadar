# Metrics

What every number on the dashboard means, and the rules all of them follow (CLAUDE.md rule
10, PLAN.md §4.1). Each metric is a view in the `mart` schema (`sql/migrations/0008`–`0010`),
and the API only reads those views, so the definitions here and in the SQL are the only ones.

All numbers come from the **current postings**: there is no history (PLAN.md §2 decision 3),
so there are no trends, and time-to-close or "postings last month" can't be computed.

## Rules

1. **Counts are exact and always shown.** A count is a fact about the postings stored, not an
   estimate, so a small one is still true: "3 new for me this week" is shown as 3.
2. **A share needs at least 10 postings under it.** When the postings it divides by number
   fewer than 10, the share is shown as "not enough data". With about 40,000 open postings,
   this only matters for a small filtered set.
3. **A share is total ÷ total.** The group's postings divided by all the postings it is a share
   of, never an average of other shares. Averaging per-company shares, for example, would give
   a company with 2 postings the same weight as one with 2,000.
4. **Groups are complete and don't overlap.** Every open posting is in exactly one region and
   exactly one workplace type, so the counts add up to all open postings and the shares to 100%.
   Postings whose facts are missing go to their own group ("Unknown", "not stated"), never out
   of the count (CLAUDE.md rule 8).
5. **No applicant counts.** Public job-board APIs don't publish them.

## Building blocks (`mart.open_jobs`)

| Term | Definition |
|---|---|
| Open posting | A row of `core.jobs` with `status = 'open'`. A posting closes only after missing from two successful runs of its board (CLAUDE.md rule 3), so a posting removed today is still open for up to two hours. A board removed from the watchlist is never fetched again, so its postings stay open until it is dealt with; the Health page shows such boards as stale. |
| Employer (`company`) | The posting's own employer on boards that hold many (`simplify`), else the board's company name. Two boards with the same employer name count together. Names come from the watchlist, so a board approved by rule can show its token ("openai"). |
| New this week (`is_new`) | First seen in the last 7 days **and** later than its board's first load. A board's first load brings every posting it has, old or new; counting them would make every posting of a newly added board (or of a new database) "new" for a week. "First seen" is when TechJobRadar first saw it, not the employer's posting date. |
| For me (`for_me`) | An alert for it was queued on Telegram (`ops.alerts_sent`), meaning it matched `config/alerts.yaml` when it first appeared. The dashboard reads that record instead of applying the rules again, so it always agrees with the alerts. A posting alerted under earlier, wider rules still counts. Not shown on the public site. |
| Intern / co-op (`is_intern_coop`) | The title contains, as a whole word in any case: intern, interns, internship, internships, co-op, coop, co op, student, stagiaire. "Internal" and "International" don't count. |
| New grad (`is_new_grad`) | The title contains, as a whole word in any case: new grad(s), college grad(s), university grad, graduate(s), entry level, entry-level, early career, early talent, junior, jr. "Undergraduate" doesn't count. A posting can be both new grad and intern ("Graduate Intern"). |

The level words were chosen against the open titles on 2026-12-17. Left out, because most of
their matches were something else: stage ("Stage Crew Chief"), placement ("Placement
Specialist"), campus ("Campus Security"), apprentice (UK apprenticeships).

### Region

Each open posting is in exactly one region, decided in this order (the first that fits wins):

| Region | Rule |
|---|---|
| Unknown | No location facts yet (not loaded since migration 0003) |
| Outside Canada | Not in Canada, remote ones included. A text naming an Ontario town outside Canada ("Richmond Hill Rd, Staten Island, NY") lands here |
| Ontario | In Canada and names an Ontario place, remote or not ("Toronto or remote") |
| Remote for Canada | In Canada, remote, and names no Ontario place |
| Rest of Canada | In Canada, not remote, outside Ontario |

"In Canada" includes remote postings open to people in Canada (`core.jobs.in_canada`,
`techjobradar/normalize/location.py`).

### Workplace type

remote, hybrid or onsite as the ATS states it; **not stated** when it says nothing or something
else. Greenhouse and the SimplifyJobs lists never state it, so "not stated" is the largest group
(59% on 2026-12-17). For "is it remote?" from the location text as well, use the `remote` fact,
which the Jobs page's Remote filter uses.

## The Market page

| Question | Metric | View |
|---|---|---|
| How much is open? | Open postings; new this week; for me; for me and new this week; data as of (the latest fetch that saw any posting) | `mart.market_summary` |
| Who is hiring most? | Open postings per employer, top 20, with how many are in Canada | `mart.open_by_company` |
| Where are the jobs? | Open postings per region, with each region's share | `mart.open_by_region` |
| Remote or not? | Open postings per workplace type, with each type's share | `mart.open_by_workplace` |

Shares are stored from 0 to 1 and shown as percentages.

## Checking the numbers

Every number above can be recomputed straight from `core.*` without the views. The tests do
this (`tests/test_mart.py`, "matches a hand-written query"), and `scripts/check_counts.sql`
does it against a real database to compare with the live page (PLAN.md Step 8's "done when").
