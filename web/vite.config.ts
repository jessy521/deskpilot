import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

// Served by the Lapwing server at /app (backend: DP_WEB_DIR). In dev, the API and sockets go to a local server,
// or to the one in LAPWING_SERVER (e.g. https://deskpilot.duckdns.org) to try the page against real computers.
const server = process.env.LAPWING_SERVER || 'http://localhost:8080'

export default defineConfig({
  define: { 'import.meta.env.VITE_LAPWING_SERVER': JSON.stringify(process.env.LAPWING_SERVER || '') },
  base: '/app/',
  plugins: [react()],
  server: {
    port: 5180,
    proxy: {
      '/api': { target: server, changeOrigin: true },
      '/ws': {
        target: server.replace(/^http/, 'ws'),
        ws: true,
        changeOrigin: true,
        // the server refuses sockets from other websites (Origin check); in dev the page is on localhost
        configure: (proxy) => proxy.on('proxyReqWs', (req) => req.setHeader('origin', new URL(server).origin)),
      },
    },
  },
  build: { sourcemap: false, target: 'es2022' },
  test: { environment: 'node' },
})
