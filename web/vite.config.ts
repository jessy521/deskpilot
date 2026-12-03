import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Served by the Lapwing server at /app (backend: DP_WEB_DIR). In dev, the API and sockets go to a local server.
export default defineConfig({
  base: '/app/',
  plugins: [react()],
  server: {
    port: 5180,
    proxy: {
      '/api': 'http://localhost:8080',
      '/ws': { target: 'ws://localhost:8080', ws: true },
    },
  },
  build: { sourcemap: false, target: 'es2022' },
  test: { environment: 'node' },
})
