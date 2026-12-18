// The Health page: is the pipeline fetching every board? One label per board from
// mart.board_health (migration 0011), problems first. The same facts drive the CloudWatch
// alarms (docs/runbook.md); this page shows them board by board.
import { formatAgo, formatCount, formatTime } from '../format.js'
import { useApi } from '../useApi.js'

// Each label's name on the page, what it means, and how worrying it is. The kind sets the
// chip's colour, and a symbol and the label's text always go with it, never colour alone.
const LABELS = {
  failed: { text: 'Failed', kind: 'critical', symbol: '✕', means: 'the latest fetch failed' },
  not_found: { text: 'Not found', kind: 'critical', symbol: '✕', means: 'the board answers 404: moved or closed' },
  suspicious_empty: { text: 'Suspicious empty', kind: 'warning', symbol: '!', means: 'suddenly empty, under 24 hours: nothing closed yet' },
  stale: { text: 'Stale', kind: 'warning', symbol: '!', means: 'left out of the latest runs for 3+ hours: still in the watchlist?' },
  unknown: { text: 'Unknown', kind: 'neutral', symbol: '?', means: 'not loaded since the status was added' },
  empty: { text: 'Empty', kind: 'neutral', symbol: '–', means: 'no postings right now' },
  ok: { text: 'OK', kind: 'good', symbol: '✓', means: 'the latest fetch returned postings' },
}
const NEEDS_A_LOOK = ['failed', 'not_found', 'suspicious_empty', 'stale']

export default function HealthPage() {
  const { data, error } = useApi('health')

  if (error) return <p role="alert" className="error">Couldn’t load board health: {error}</p>
  if (!data) return <p className="muted">Loading board health…</p>

  const problems = data.boards.filter((board) => NEEDS_A_LOOK.includes(board.health))
  const total = data.boards.length

  return (
    <section aria-labelledby="health-title" className="stack">
      <div className="page-heading">
        <h1 id="health-title">Health</h1>
        <p className="muted">
          Latest fetch {formatTime(data.latest_fetch)} ({formatAgo(data.latest_fetch)}) ·{' '}
          {formatCount(total)} boards tracked
        </p>
      </div>

      <ul className="chips" aria-label="Boards by health">
        {Object.entries(LABELS).map(([key, label]) => (
          <li key={key} className={`chip ${label.kind}`} title={label.means}>
            <span aria-hidden="true">{label.symbol}</span> {label.text}{' '}
            <strong>{formatCount(data.counts[key] ?? 0)}</strong>
          </li>
        ))}
      </ul>

      {data.counts.unknown === total && total > 0 && (
        <p className="muted">
          No board has been loaded since the fetch status was added (migration 0007); the next
          load fills it in.
        </p>
      )}

      <section className="card" aria-labelledby="problems-title">
        <h2 id="problems-title">Needs a look</h2>
        {problems.length > 0 ? (
          <BoardTable boards={problems} />
        ) : (
          <p className="muted">Nothing: no failed, missing, suspicious or stale board.</p>
        )}
      </section>

      <details className="card">
        <summary>
          <h2>All {formatCount(total)} boards</h2>
        </summary>
        <BoardTable boards={data.boards} />
      </details>
    </section>
  )
}

function BoardTable({ boards }) {
  return (
    <div className="table-wrap flat">
      <table className="jobs">
        <thead>
          <tr>
            <th scope="col">Board</th>
            <th scope="col">Source</th>
            <th scope="col">Health</th>
            <th scope="col">Last fetched</th>
            <th scope="col" className="number">Open postings</th>
          </tr>
        </thead>
        <tbody>
          {boards.map((board) => {
            const label = LABELS[board.health] ?? LABELS.unknown
            return (
              <tr key={board.board_id}>
                <td>{board.name}</td>
                <td className="muted">{board.source}</td>
                <td>
                  <span className={`chip small ${label.kind}`} title={label.means}>
                    <span aria-hidden="true">{label.symbol}</span> {label.text}
                  </span>
                  {board.health === 'suspicious_empty' && (
                    <span className="muted small"> since {formatTime(board.empty_since)}</span>
                  )}
                </td>
                <td className="nowrap">{formatAgo(board.last_fetched_at)}</td>
                <td className="number">{formatCount(board.open_postings)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
