import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    // `make web` serves the page on :5173 and forwards /api to FastAPI (`make api`) on :8000.
    // The browser sees one origin, so the API needs no CORS settings. On AWS, CloudFront does
    // the same job: one domain, /api/* to the API, everything else to the built files.
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
})
