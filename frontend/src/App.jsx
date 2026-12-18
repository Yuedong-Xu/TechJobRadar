// The shell: the header with the three pages, and the page the hash names.
import HealthPage from './pages/HealthPage.jsx'
import InternsPage from './pages/InternsPage.jsx'
import JobsPage from './pages/JobsPage.jsx'
import MarketPage from './pages/MarketPage.jsx'
import { makeHash, useHashRoute } from './route.js'
import { useApi } from './useApi.js'

const TITLES = { jobs: 'Jobs', interns: 'Interns', market: 'Market', health: 'Health' }

export default function App() {
  const { page, params } = useHashRoute()
  // The public site hides "for me" and doesn't list SimplifyJobs postings. The API enforces
  // that itself; the page only leaves out the controls that would ask for them.
  const isPublic = useApi('config').data?.public ?? true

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
        {page === 'jobs' && <JobsPage params={params} isPublic={isPublic} />}
        {page === 'interns' && <InternsPage params={params} />}
        {page === 'market' && <MarketPage params={params} />}
        {page === 'health' && <HealthPage />}
      </main>
    </>
  )
}
