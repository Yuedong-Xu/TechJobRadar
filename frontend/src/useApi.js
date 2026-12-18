// One hook for every page's API call: fetch, cancel stale requests, report loading and errors.
import { useEffect, useState } from 'react'
import { getJson } from './api.js'

/**
 * GET /api/<path>?<params>, again whenever path or params change. Returns
 * {data, loading, error}; data keeps the previous answer while the next one loads, so the page
 * doesn't flash empty.
 *
 * - If params change before the answer arrives, the old request is cancelled, so a slow,
 *   stale answer can never overwrite a newer one (a race condition).
 * - "Loading" isn't stored: it is "the latest answer is for another request", worked out on
 *   every render from the request key each answer is tagged with.
 */
export function useApi(path, params = {}) {
  const requestKey = JSON.stringify([path, params])
  const [answer, setAnswer] = useState({ key: null, data: null, error: null })

  useEffect(() => {
    const controller = new AbortController()
    const [requestPath, requestParams] = JSON.parse(requestKey)
    getJson(requestPath, requestParams, controller.signal)
      .then((data) => setAnswer({ key: requestKey, data, error: null }))
      .catch((reason) => {
        if (reason.name === 'AbortError') return
        setAnswer((previous) => ({ key: requestKey, data: previous.data, error: reason.message }))
      })
    return () => controller.abort()
  }, [requestKey])

  const loading = answer.key !== requestKey
  return { data: answer.data, loading, error: loading ? null : answer.error }
}
