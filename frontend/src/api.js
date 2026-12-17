// Calls to the dashboard's API (techjobradar/api/app.py). Every call is a GET returning JSON;
// the shapes are the pydantic models in app.py, listed at http://localhost:8000/docs.

/**
 * GET /api/<path>?<params> and return the parsed JSON. Params that are false, empty or
 * undefined are left out, so the URL only names the filters switched on.
 * signal (from an AbortController) cancels the request when its answer is no longer wanted.
 */
export async function getJson(path, params = {}, signal) {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== false && value !== '' && value !== undefined && value !== null) {
      query.set(key, String(value))
    }
  }
  const url = `/api/${path}${query.size ? `?${query}` : ''}`
  const response = await fetch(url, { signal })
  if (!response.ok) {
    throw new Error(`The API answered ${response.status} for ${url}`)
  }
  return response.json()
}
