import React, { lazy, Suspense, useEffect, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

const LegacyLingnet = lazy(() => import('./route'))
const Lingnet2 = lazy(() => import('./preview'))

type ReleaseMode = 'off' | 'enabled' | 'primary'

export default function LingnetProduction(services: ReactRouteServices) {
  const [release, setRelease] = useState<{ mode: ReleaseMode; sessionAvailable: boolean }>()
  const { route, account } = services
  const secondary = route.path === '/cluster/lingnet2'
  const forceLegacy = new URLSearchParams(route.fullPath.split('#', 1)[0].split('?')[1]).get('lingnet') === 'legacy'

  useEffect(() => {
    const controller = new AbortController()
    async function checkRelease() {
      const response = await fetch('/api/lingnet-host/release', { cache: 'no-store', signal: controller.signal })
      const data = response.ok ? await response.json() : null
      const mode = data?.mode === 'primary' ? 'primary' : data?.mode === 'enabled' ? 'enabled' : 'off'
      const session = /^#sessions\/(codex|claude-code|dsh)\/([a-zA-Z0-9_.-]+)$/.exec(route.hash)
      let sessionAvailable = !session
      const token = account.getSnapshot().token
      if (mode === 'primary' && !forceLegacy && !secondary && session && token) {
        const path = `/api/lingnet2/api/sessions/${session[1]}/${encodeURIComponent(session[2])}`
        sessionAvailable = await fetch(path, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store',
          signal: controller.signal }).then(result => {
          void result.body?.cancel()
          return result.ok
        }).catch(() => false)
      }
      if (!controller.signal.aborted) setRelease({ mode, sessionAvailable })
    }
    void checkRelease().catch(() => { if (!controller.signal.aborted) setRelease({ mode: 'off', sessionAvailable: false }) })
    return () => controller.abort()
  }, [account, forceLegacy, route.hash, secondary])

  if (!release) return <p role="status">正在连接灵网</p>
  const { mode, sessionAvailable } = release
  const useLingnet2 = mode !== 'off' && (secondary || (mode === 'primary' && !forceLegacy && sessionAvailable &&
    (!route.hash || /^#sessions(?:\/|$)/.test(route.hash))))
  const legacyHref = '/cluster/lingnet?lingnet=legacy' + route.hash
  if (secondary && mode === 'off') return <p>灵网二代未启用。<a href={legacyHref}>打开灵网</a></p>
  return <div style={{ display: 'flex', flexDirection: 'column', flex: 1, height: '100%', minHeight: 0 }}>
    {useLingnet2 && <nav aria-label="灵网版本" style={{ display: 'flex', gap: 12, padding: '4px 12px' }}>
      <a href={legacyHref}>旧版会话</a><a href="/cluster/lingnet?lingnet=legacy#node">设备设置</a>
    </nav>}
    <Suspense fallback={<p role="status">正在加载灵网</p>}>
      {useLingnet2 ? <Lingnet2 key={route.hash} {...services} production /> : <LegacyLingnet {...services} />}
    </Suspense>
  </div>
}
