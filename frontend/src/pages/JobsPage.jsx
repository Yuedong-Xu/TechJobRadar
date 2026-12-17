// The Jobs page: open postings with filters, 50 per page, each linking to the original posting.
// It shows only title, employer, location, workplace and when it was first seen (CLAUDE.md
// rule 6); the description stays on the employer's site.
//
// The URL's hash holds the filters (route.js), so it is the one source of truth: ticking a box
// writes the hash, and the page re-reads it and asks the API again. Canada is on unless the
// hash says canada=0, since that is the job search this tool is for.
import { useEffect, useState } from 'react'
import { getJson } from '../api.js'
import { formatCount, formatDaysAgo } from '../format.js'
import { makeHash } from '../route.js'

const FLAGS = [
  { key: 'canada', label: 'Canada' },
  { key: 'ontario', label: 'Ontario' },
  { key: 'remote', label: 'Remote' },
  { key: 'new', label: 'New this week' },
  { key: 'for_me', label: 'For me' },
]
const LEVELS = [
  { value: '', label: 'All levels' },
  { value: 'intern_coop', label: 'Intern / co-op' },
  { value: 'new_grad', label: 'New grad' },
]

/** Read the filters from the hash's params. */
function readFilters(params) {
  return {
    canada: params.get('canada') !== '0', // on by default
    ontario: params.get('ontario') === '1',
    remote: params.get('remote') === '1',
    new: params.get('new') === '1',
    for_me: params.get('for_me') === '1',
    level: params.get('level') ?? '',
    q: params.get('q') ?? '',
    page: Math.max(1, Number.parseInt(params.get('page') ?? '1', 10) || 1),
  }
}

/** Write filters to the hash. Any change but the page itself goes back to page 1. */
function go(filters, changes) {
  const next = { ...filters, page: 1, ...changes }
  window.location.hash = makeHash('jobs', {
    ...next,
    canada: next.canada ? undefined : '0',
    page: next.page > 1 ? next.page : undefined,
  })
}

export default function JobsPage({ params }) {
  const filters = readFilters(params)
  const apiParams = { ...filters, q: filters.q.trim() }
  const requestKey = JSON.stringify(apiParams) // asks again whenever any filter changes

  // The latest answer, tagged with the request it answers. "Loading" isn't stored: it is
  // simply "the latest answer is for another request", worked out on every render.
  const [answer, setAnswer] = useState({ key: null, body: null, error: null })
  const loading = answer.key !== requestKey
  const result = answer.body // the previous page stays visible while the next one loads
  const error = loading ? null : answer.error

  useEffect(() => {
    // If the filters change before the answer arrives, the old request is cancelled, so a
    // slow, stale answer can never overwrite the newer one.
    const controller = new AbortController()
    getJson('jobs', JSON.parse(requestKey), controller.signal)
      .then((body) => setAnswer({ key: requestKey, body, error: null }))
      .catch((reason) => {
        if (reason.name === 'AbortError') return
        setAnswer((previous) => ({ key: requestKey, body: previous.body, error: reason.message }))
      })
    return () => controller.abort()
  }, [requestKey])

  return (
    <section aria-labelledby="jobs-title">
      <h1 id="jobs-title" className="visually-hidden">Open postings</h1>
      <Filters filters={filters} />

      {error && <p role="alert" className="error">Couldn’t load postings: {error}</p>}
      {result && (
        <>
          <p className="result-count" aria-live="polite">
            {formatCount(result.total)} open posting{result.total === 1 ? '' : 's'}
            {loading && <span className="muted"> · updating…</span>}
          </p>
          {result.jobs.length > 0 ? (
            <JobTable jobs={result.jobs} />
          ) : (
            <p className="muted">No open postings match these filters.</p>
          )}
          <Pager page={result.page} pages={result.pages} filters={filters} />
        </>
      )}
      {!result && loading && <p className="muted">Loading postings…</p>}
    </section>
  )
}

function Filters({ filters }) {
  // The keyword box keeps its own text and writes it to the hash 300 ms after typing stops,
  // so the API isn't asked once per keystroke.
  const [keyword, setKeyword] = useState(filters.q)
  // When the hash's keyword changes from outside the box (Back, a bookmark), show it. This is
  // done during render, React's way to adjust state when a prop changes, not in an effect.
  const [shownQ, setShownQ] = useState(filters.q)
  if (filters.q !== shownQ) {
    setShownQ(filters.q)
    setKeyword(filters.q)
  }
  useEffect(() => {
    if (keyword === filters.q) return undefined
    const timer = setTimeout(() => go(filters, { q: keyword }), 300)
    return () => clearTimeout(timer)
  })

  return (
    <form className="filters" onSubmit={(event) => event.preventDefault()}>
      <fieldset>
        <legend className="visually-hidden">Show only</legend>
        {FLAGS.map(({ key, label }) => (
          <label key={key} className="check">
            <input
              type="checkbox"
              checked={filters[key]}
              onChange={(event) => go(filters, { [key]: event.target.checked })}
            />
            {label}
          </label>
        ))}
      </fieldset>
      <label className="select">
        <span className="visually-hidden">Level</span>
        <select value={filters.level} onChange={(event) => go(filters, { level: event.target.value })}>
          {LEVELS.map(({ value, label }) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
      </label>
      <label className="search">
        <span className="visually-hidden">Keyword in title or company</span>
        <input
          type="search"
          placeholder="Keyword in title or company"
          maxLength={100}
          value={keyword}
          onChange={(event) => setKeyword(event.target.value)}
        />
      </label>
    </form>
  )
}

function JobTable({ jobs }) {
  return (
    <div className="table-wrap">
      <table className="jobs">
        <thead>
          <tr>
            <th scope="col">Title</th>
            <th scope="col">Company</th>
            <th scope="col">Location</th>
            <th scope="col">Workplace</th>
            <th scope="col">First seen</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.job_id}>
              <td>
                {job.url ? (
                  <a href={job.url} target="_blank" rel="noopener noreferrer">{job.title}</a>
                ) : (
                  job.title
                )}
                {job.is_new && <span className="badge">New</span>}
              </td>
              <td>{job.company}</td>
              <td className="location">{job.location ?? '—'}</td>
              <td>{job.workplace}</td>
              <td className="nowrap">{formatDaysAgo(job.first_seen_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Pager({ page, pages, filters }) {
  if (pages <= 1) return null
  return (
    <nav className="pager" aria-label="Pages of postings">
      <button type="button" disabled={page <= 1} onClick={() => go(filters, { page: page - 1 })}>
        ‹ Previous
      </button>
      <span>
        Page {formatCount(page)} of {formatCount(pages)}
      </span>
      <button type="button" disabled={page >= pages} onClick={() => go(filters, { page: page + 1 })}>
        Next ›
      </button>
    </nav>
  )
}
