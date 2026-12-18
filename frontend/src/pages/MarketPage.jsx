// The Market page: the simple counts of PLAN.md §4.1, each defined in docs/metrics.md.
// Every number comes from GET /api/market, which reads the mart views; nothing is computed
// here but bar widths, so the page always agrees with `make check-counts`.
import { BarChart, StatTile } from '../components/charts.jsx'
import { formatAgo, formatCount, formatTime } from '../format.js'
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
          note="As the job board states it. Greenhouse and SimplifyJobs never say; Workable says only whether a job is remote."
          rows={data.workplaces.map((row) => ({ ...row, label: row.workplace }))}
        />
      </div>

      <TopCompanies companies={data.top_companies} rank={rank} />
    </section>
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
