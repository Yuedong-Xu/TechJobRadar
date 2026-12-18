// The Interns page: the intern and co-op market of the GTA, Ontario or Canada (PLAN.md Step 9,
// docs/metrics.md). Every number comes from GET /api/interns, which reads the mart.intern_*
// views. Each chart says how many postings it rests on, because the samples are small: pay and
// skills come from only some postings.
import { BarChart, StatTile } from '../components/charts.jsx'
import { formatCount } from '../format.js'
import { makeHash } from '../route.js'
import { useApi } from '../useApi.js'

const AREAS = [
  { key: 'gta', label: 'GTA' },
  { key: 'ontario', label: 'Ontario' },
  { key: 'canada', label: 'Canada' },
]

/** Jobs page filters that show an area's internships (the Jobs page's level is intern already). */
function jobsIn(area, extra = {}) {
  const place = { gta: { gta: true }, ontario: { ontario: true }, canada: {} }[area]
  return makeHash('jobs', { ...place, ...extra })
}

export default function InternsPage({ params }) {
  const area = AREAS.some(({ key }) => key === params.get('area')) ? params.get('area') : 'gta'
  const { data, loading, error } = useApi('interns', { area })

  if (error) return <p role="alert" className="error">Couldn’t load the intern market: {error}</p>
  if (!data) return <p className="muted">Loading the intern market…</p>

  const pay = data.pay
  const payValue = pay.median_hourly_cad === null ? 'not enough data' : `$${pay.median_hourly_cad.toFixed(2)}`
  const payNote =
    pay.median_hourly_cad === null
      ? `${formatCount(pay.postings)} postings state CAD pay; 10 are needed`
      : `per hour, CAD · middle half $${pay.p25_hourly_cad.toFixed(2)}–$${pay.p75_hourly_cad.toFixed(2)} · ${formatCount(pay.postings)} postings`

  return (
    <section aria-labelledby="interns-title" className="stack">
      <div className="page-heading card-heading">
        <div>
          <h1 id="interns-title">Internships and co-ops</h1>
          <p className="muted">Open now in {data.area}{loading && ' · updating…'}</p>
        </div>
        <div className="toggle" role="group" aria-label="Area">
          {AREAS.map(({ key, label }) => (
            <a key={key} href={makeHash('interns', { area: key === 'gta' ? undefined : key })} aria-pressed={key === area}>
              {label}
            </a>
          ))}
        </div>
      </div>

      <div className="tiles">
        <StatTile label="Open internships" value={data.open_postings} href={jobsIn(area)} />
        <StatTile label="New this week" value={data.new_this_week} href={jobsIn(area, { new: true })} />
        <StatTile label="Median pay" value={payValue} note={payNote} />
      </div>

      <div className="two-columns">
        <BarChart
          title="What kind of role?"
          note="Read from the title; SimplifyJobs’ own category when the title doesn’t say."
          rows={data.roles.map((row) => ({ ...row, label: row.role }))}
        />
        <BarChart
          title="When do they start?"
          note={`${formatCount(data.with_start_term)} of ${formatCount(data.open_postings)} postings say.`}
          rows={data.terms.map((row) => ({ ...row, label: row.term }))}
        />
        <BarChart
          title="How long?"
          note={`${formatCount(data.with_duration)} of ${formatCount(data.open_postings)} postings say; most don’t.`}
          rows={data.durations.map((row) => ({ ...row, label: row.duration }))}
        />
        <BarChart
          title="Which kinds of skills do they ask for?"
          note={`Share of the ${formatCount(data.with_description)} postings with a description (SimplifyJobs lists have none) that name at least one skill of the kind.`}
          rows={data.skill_categories.map((row) => ({ label: row.category, open_postings: row.postings, share: row.share }))}
        />
      </div>

      <SkillsByCategory skills={data.skills} categories={data.skill_categories} />

      <section className="card" aria-labelledby="employers-title">
        <h2 id="employers-title">Who hires the most interns?</h2>
        {data.employers.length > 0 ? (
          <div className="table-wrap flat">
            <table className="jobs">
              <thead>
                <tr>
                  <th scope="col">#</th>
                  <th scope="col">Employer</th>
                  <th scope="col" className="number">Open internships</th>
                </tr>
              </thead>
              <tbody>
                {data.employers.map((employer, index) => (
                  <tr key={employer.company}>
                    <td className="muted">{index + 1}</td>
                    <td>
                      <a href={jobsIn(area, { q: employer.company })}>{employer.company}</a>
                    </td>
                    <td className="number">{formatCount(employer.open_postings)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted">No open internships in {data.area}.</p>
        )}
      </section>
    </section>
  )
}

/**
 * Every skill asked for, grouped by category in the categories' order, most asked first within
 * each. Small numbers on purpose: a skill named by 2 postings shows "2", so nothing is hidden by
 * a top-N cut, and nothing pretends to be a share of a tiny sample.
 */
function SkillsByCategory({ skills, categories }) {
  const groups = categories
    .map(({ category }) => ({ category, skills: skills.filter((skill) => skill.category === category) }))
    .filter((group) => group.skills.length > 0)
  return (
    <section className="card" aria-labelledby="skills-title">
      <h2 id="skills-title">Every skill asked for, by kind</h2>
      {groups.length === 0 ? (
        <p className="muted">No skills found in these postings’ descriptions.</p>
      ) : (
        <dl className="skill-groups">
          {groups.map((group) => (
            <div key={group.category} className="skill-group">
              <dt>{group.category}</dt>
              <dd>
                <ul className="chips">
                  {group.skills.map((skill) => (
                    <li key={skill.skill} className="chip small" title={`${skill.postings} of ${skill.described_postings} postings with a description`}>
                      {skill.skill} <strong>{formatCount(skill.postings)}</strong>
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}
