// The shell: the header with the three pages, and the page the hash names.
import JobsPage from './pages/JobsPage.jsx'
import { makeHash, useHashRoute } from './route.js'

const TITLES = { jobs: 'Jobs', market: 'Market', health: 'Health' }

export default function App() {
  const { page, params } = useHashRoute()

  return (
    <>
      <header className="site-header">
        <a className="brand" href={makeHash('jobs')}>TechJobRadar</a>
        <nav aria-label="Pages">
          {Object.entries(TITLES).map(([key, title]) => (
            <a key={key} href={makeHash(key)} aria-current={key === page ? 'page' : undefined}>
              {title}
            </a>
          ))}
        </nav>
      </header>
      <main>
        {page === 'jobs' && <JobsPage params={params} />}
        {page !== 'jobs' && <p className="muted">The {TITLES[page]} page comes next.</p>}
      </main>
    </>
  )
}
