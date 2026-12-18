// The Market page: the simple counts of PLAN.md §4.1, each defined in docs/metrics.md.
// Every number comes from GET /api/market, which reads the mart views; nothing is computed
// here but bar widths, so the page always agrees with `make check-counts`.
import { formatAgo, formatCount, formatShare, formatTime } from '../format.js'
import { makeHash } from '../route.js'
import { useApi } from '../useApi.js'

export default function MarketPage({ params }) {
  const rank = params.get('rank') === 'in_canada' ? 'in_canada' : 'open'
  const { data, loading, error } = useApi('market', { rank_companies_by: rank })

  if (error) return <p role="alert" className="error">Couldn’t load the market: {error}</p>
  if (!data) return <p className="muted">Loading the market…</p>

  return (
    <section aria-labelledby="market-title" className="stack">
      <div className="page-heading">
        <h1 id="market-title">Market</h1>
        <p className="muted">
          Open postings right now · data as of {formatTime(data.data_as_of)} (
          {formatAgo(data.data_as_of)}){loading && ' · updating…'}
        </p>
      </div>

      <div className="tiles">
        <StatTile
          label="Open postings"
          value={data.open_postings}
          href={makeHash('jobs', { canada: '0', level: 'all' })}
        />
        <StatTile
          label="New this week"
          value={data.new_this_week}
          href={makeHash('jobs', { canada: '0', level: 'all', new: true })}
        />
        {data.for_me !== null && ( // null on the public site, which says nothing about my alerts
          <StatTile
            label="Match my alerts"
            value={data.for_me}
            note={`${formatCount(data.for_me_new_this_week)} new this week`}
            href={makeHash('jobs', { canada: '0', level: 'all', for_me: true })}
          />
        )}
      </div>

      <div className="two-columns">
        <BarChart
          title="Where are the jobs?"
          rows={data.regions.map((row) => ({ ...row, label: row.region }))}
        />
        <BarChart
          title="Remote or not?"
          note="As the job board states it; Greenhouse and SimplifyJobs never say."
          rows={data.workplaces.map((row) => ({ ...row, label: row.workplace }))}
        />
      </div>

      <TopCompanies companies={data.top_companies} rank={rank} />
    </section>
  )
}

/** One headline number. The whole tile links to the postings it counts. */
function StatTile({ label, value, note, href }) {
  return (
    <a className="tile" href={href}>
      <span className="tile-label">{label}</span>
      <span className="tile-value">{formatCount(value)}</span>
      {note && <span className="tile-note">{note}</span>}
    </a>
  )
}

/**
 * Horizontal bars, one per category, all one colour: the chart shows one quantity (open
 * postings), so colour carries nothing and the category is named next to its bar. Each bar
 * starts at zero and its length is its count over the largest count. The count and share are
 * written at the bar's end, and repeated in the hover title.
 */
function BarChart({ title, note, rows }) {
  const largest = Math.max(1, ...rows.map((row) => row.open_postings))
  return (
    <figure className="card chart">
      <figcaption>
        <h2>{title}</h2>
        {note && <p className="muted small">{note}</p>}
      </figcaption>
      <ul className="bars">
        {rows.map((row) => {
          const summary = `${row.label}: ${formatCount(row.open_postings)} open postings, ${formatShare(row.share)} of all`
          return (
            <li key={row.label} className="bar-row" title={summary}>
              <span className="bar-label">{row.label}</span>
              <span className="bar-track" aria-hidden="true">
                <span
                  className="bar"
                  style={{ width: `${(row.open_postings / largest) * 100}%` }}
                />
              </span>
              <span className="bar-value">
                {formatCount(row.open_postings)}
                <span className="muted"> · {formatShare(row.share)}</span>
              </span>
            </li>
          )
        })}
      </ul>
    </figure>
  )
}

/** "Who is hiring most?": the top 20 employers, ranked by all their postings or by Canada's. */
function TopCompanies({ companies, rank }) {
  return (
    <section className="card" aria-labelledby="top-title">
      <div className="card-heading">
        <h2 id="top-title">Who is hiring most?</h2>
        <div className="toggle" role="group" aria-label="Rank employers by">
          <a href={makeHash('market')} aria-pressed={rank === 'open'}>
            All postings
          </a>
          <a href={makeHash('market', { rank: 'in_canada' })} aria-pressed={rank === 'in_canada'}>
            In Canada
          </a>
        </div>
      </div>
      <div className="table-wrap flat">
        <table className="jobs">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Employer</th>
              <th scope="col" className="number">Open postings</th>
              <th scope="col" className="number">In Canada</th>
            </tr>
          </thead>
          <tbody>
            {companies.map((company, index) => (
              <tr key={company.company}>
                <td className="muted">{index + 1}</td>
                <td>
                  <a href={makeHash('jobs', { canada: rank === 'in_canada' ? undefined : '0', level: 'all', q: company.company })}>
                    {company.company}
                  </a>
                </td>
                <td className="number">{formatCount(company.open_postings)}</td>
                <td className="number">{formatCount(company.open_in_canada)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}
