// Pieces the Market and Interns pages share: a headline number, and a horizontal bar chart.
import { formatCount, formatShare } from '../format.js'

/** One headline number. The whole tile links to the postings it counts. */
export function StatTile({ label, value, note, href }) {
  const Tag = href ? 'a' : 'div'
  return (
    <Tag className="tile" href={href}>
      <span className="tile-label">{label}</span>
      <span className="tile-value">{typeof value === 'number' ? formatCount(value) : value}</span>
      {note && <span className="tile-note">{note}</span>}
    </Tag>
  )
}

/**
 * Horizontal bars, one per category, all one colour: the chart shows one quantity (open
 * postings), so colour carries nothing and the category is named next to its bar. Each bar
 * starts at zero and its length is its count over the largest count. The count and share are
 * written at the bar's end, and repeated in the hover title.
 */
export function BarChart({ title, note, rows }) {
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
