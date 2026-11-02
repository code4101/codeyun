/* ProjectGraph shell cache.
 *
 * Only the HTML shells of the graph page (the SPA index under /notes/project-graph and
 * the embed/plate iframe pages) are served from cache and revalidated in the background
 * (stale-while-revalidate): each costs a full round trip otherwise, while hashed assets
 * are already immutable in the HTTP cache. Every other request passes through untouched.
 * A new deployment therefore shows up on the second load at the latest; old assets stay
 * on the server (see scripts/deploy_frontend_yun.py), so a stale shell still works.
 */
const CACHE = 'codeyun-pgraph-shell-v1'
const SHELLS = ['/plugins/project-graph/embed.html', '/plugins/project-graph/plate.html']

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys()) if (name.startsWith('codeyun-pgraph-shell-') && name !== CACHE) await caches.delete(name)
    await self.clients.claim()
  })())
})

function shellKey(request) {
  if (request.method !== 'GET') return null
  const url = new URL(request.url)
  if (url.origin !== self.location.origin) return null
  if (request.mode === 'navigate' && (url.pathname === '/notes/project-graph' || url.pathname.startsWith('/notes/project-graph/'))) return '/notes/project-graph'
  return SHELLS.includes(url.pathname) ? url.pathname : null
}

self.addEventListener('fetch', event => {
  const key = shellKey(event.request)
  if (!key) return
  event.respondWith((async () => {
    const cache = await caches.open(CACHE)
    const cached = await cache.match(key)
    const fresh = fetch(event.request.url, { cache: 'no-cache', credentials: 'same-origin' }).then(async response => {
      if (response.ok && (response.headers.get('content-type') || '').includes('text/html')) await cache.put(key, response.clone())
      return response
    })
    if (cached) {
      event.waitUntil(fresh.catch(() => undefined))
      return cached
    }
    return fresh
  })())
})
