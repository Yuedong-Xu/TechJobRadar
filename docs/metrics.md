# Metrics

What every number on the dashboard means, and the rules all of them follow (CLAUDE.md rule
10, PLAN.md §4.1). Each metric is a view in the `mart` schema (`sql/migrations/0008`–`0014`),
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
(59% on 2026-12-17). Workable says only whether a job is remote, so its other postings are
"not stated" too: on-site and hybrid can't be told apart. For "is it remote?" from the location text as well, use the `remote` fact,
which the Jobs page's Remote filter uses.

## The Market page

| Question | Metric | View |
|---|---|---|
| How much is open? | Open postings; new this week; for me; for me and new this week; data as of (the latest fetch that saw any posting) | `mart.market_summary` |
| Who is hiring most? | Open postings per employer, top 20, with how many are in Canada | `mart.open_by_company` |
| Where are the jobs? | Open postings per region, with each region's share | `mart.open_by_region` |
| Remote or not? | Open postings per workplace type, with each type's share | `mart.open_by_workplace` |

Shares are stored from 0 to 1 and shown as percentages.

## The Interns page (Step 9)

Open intern and co-op postings (`is_intern_coop`) in one of three areas, which nest: every GTA
posting is in Ontario, every Ontario posting in Canada (`mart.intern_*`, migration 0014).

| Term | Definition |
|---|---|
| GTA | Names a place in the Greater Toronto Area: Toronto and the regions of Durham, York, Peel and Halton (`core.jobs.in_gta`, `techjobradar/normalize/location.py`). Waterloo, Kitchener, Hamilton and Ottawa count in Ontario only. GTA town names that are also places elsewhere (Burlington, Milton, Markham, Richmond Hill...) count only when the same text says Ontario, ON or Canada |
| Ontario, Canada | The Market page's regions: Ontario is in Canada and names an Ontario place; Canada is in Canada or remote for Canada |
| Role | One of 15, read from the title in a fixed order: Data engineering, Machine learning & AI, Data science, Quant, Data & business analysis, Hardware & engineering, IT, cloud & security, Full stack, Mobile, Frontend, Backend, Product management, Design, Software (general), Business & other. A title naming no role falls back to SimplifyJobs' category. Most software titles name no specialty, so "Software (general)" is large |
| Start term | "Season YYYY": SimplifyJobs' `terms` first, then the title, then a season in the description (not one after "graduating"), then a start month in the description, mapped to Canadian co-op terms (January–April Winter, May–August Summer, September–December Fall) |
| Length | 4, 8, 12 or 16 months, from the title, else from the description where the number comes with words that make it the internship's ("8-month co-op term", "Duration: 8 months", "for 4 months"). A range ("4 to 8", "8 or 12") counts as its first number |
| Hourly pay (CAD) | The middle of the structured CAD pay range, per hour: hourly as given, weekly ÷ 40, monthly × 12 ÷ 2,080, yearly ÷ 2,080 (an assumption: 40 hours a week, 52 weeks). Other currencies are left out, not converted. Shown as the median and the quartiles, only from 10 postings with a CAD range |
| Skills | The dictionary skills (66, `techjobradar/normalize/skills.py`) a description names, as whole words. A skill's share = postings naming it ÷ postings with a description. A category's share = postings naming at least one of its skills ÷ the same denominator; a posting counts once per category |

**Where the facts come from, and how often they exist.** Start terms, lengths and skills are read
from descriptions, only for internship titles. Pay comes from structured fields only. On the GTA
data of 2026-12-18 (157 internships): 70% stated a start term, 4% a length, 5% a CAD pay range,
and 37% had a description (SimplifyJobs postings, most of the GTA's, have none). Each chart says
how many postings it rests on.

**Pay that is left out.** Greenhouse states no period: its range's title decides ("Hourly Pay
Range"), else the size (under 500 hourly, from 10,000 yearly, between left out). A range that
can't be pay for its period is dropped rather than guessed ("1 YEAR" for 40 to 51, seen on
Ashby). Commission ("On Target Earnings") isn't pay. Pay written only in the description is not
read, and Workable has no pay field, so its internships never count toward pay.

**Precision checked.** Skills: 40 random matches in Canadian intern descriptions, read in context,
were all right (2026-12-18). Roles and terms: the rules were refined on the 302 intern titles in
Canada until a sample of each category read right.

**Known limits.**
- "Rust-proof" counts as the Rust language: capital-letter rules can't tell them apart.
- React Native counts as React too (it is built on React).
- A start month in a title ("(May - August)") isn't read; only seasons are, in titles.
- Go, R and C are not in the dictionary: they are too often a word or a letter.
- Headcount isn't published by public board APIs: each posting counts once, however many it hires.

## Checking the numbers

Every number above can be recomputed straight from `core.*` without the views. The tests do
this (`tests/test_mart.py`, "matches a hand-written query"), and `sql/check_counts.sql`
does it against a real database to compare with the live page (PLAN.md Step 8's "done when").
