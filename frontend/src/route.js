// The page and its filters live in the URL's hash: #/jobs?canada=1&level=intern_coop&page=2.
//
// - Back, forward, reload and bookmarks all work, because the state is in the address.
// - Everything after # stays in the browser, so S3 + CloudFront serve one index.html for
//   every page, with no rewrite rules. (A router library would do this too; three pages
//   don't need one.)
import { useEffect, useState } from 'react'

export const PAGES = ['jobs', 'interns', 'market', 'health']

/** Read the hash: {page: 'jobs', params: URLSearchParams}. An unknown page means 'jobs'. */
export function readHash(hash = window.location.hash) {
  const [path, query = ''] = hash.replace(/^#\/?/, '').split('?')
  return { page: PAGES.includes(path) ? path : 'jobs', params: new URLSearchParams(query) }
}

/** Build a hash for a page and its params, leaving out those that are off or empty. */
export function makeHash(page, params = {}) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === true) query.set(key, '1')
    else if (value !== false && value !== '' && value !== undefined && value !== null) {
      query.set(key, String(value))
    }
  }
  return `#/${page}${query.size ? `?${query}` : ''}`
}

/** The current route, re-read whenever the hash changes (a link, back, forward). */
export function useHashRoute() {
  const [route, setRoute] = useState(() => readHash())
  useEffect(() => {
    const onChange = () => setRoute(readHash())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return route
}
