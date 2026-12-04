// Lapwing's service worker: only what makes the browser offer "Install" and shows a friendly page offline.
// It never caches the app's code, so the page always runs the version the server has now.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

const OFFLINE = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Lapwing: offline</title><meta name="color-scheme" content="light dark"></head>
<body style="font:15px -apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;text-align:center;margin:0;padding:24px">
<div><h1 style="font-size:20px">You're offline</h1><p>Lapwing needs the internet to reach your computers.<br>It will work again as soon as you're back online.</p>
<p><a href="/app/">Try again</a></p></div></body></html>`

self.addEventListener('fetch', (e) => {
  if (e.request.mode !== 'navigate') return // everything else: straight to the network, as without a worker
  e.respondWith(fetch(e.request).catch(() => new Response(OFFLINE, { headers: { 'Content-Type': 'text/html; charset=utf-8' } })))
})
