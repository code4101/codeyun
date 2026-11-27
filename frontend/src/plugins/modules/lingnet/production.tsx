import React, { lazy, Suspense, useEffect, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'

const LegacyLingnet = lazy(() => import('./route'))
const Lingnet2 = lazy(() => import('./preview'))

type ReleaseMode = 'off' | 'enabled' | 'primary'

export default function LingnetProduction(services: ReactRouteServices) {
  const [release, setRelease] = useState<{
    generation: number; mode: ReleaseMode; checkedSession: string | null; sessionAvailable: boolean
  }>()
  const { route, account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const secondary = route.path === '/cluster/lingnet2'
  const forceLegacy = new URLSearchParams(route.fullPath.split('#', 1)[0].split('?')[1]).get('lingnet') === 'legacy'
  const session = /^#sessions\/(codex|claude-code|dsh)\/([a-zA-Z0-9_.-]+)$/.exec(route.hash)
  const sessionPath = session ? `/api/lingnet2/api/sessions/${session[1]}/${encodeURIComponent(session[2])}` : null
  const target = forceLegacy || secondary ? null : sessionPath

  useEffect(() => {
    const controller = new AbortController()
    async function checkRelease() {
      const response = await fetch('/api/lingnet-host/release', { cache: 'no-store', signal: controller.signal })
      const data = response.ok ? await response.json() : null
      const mode = data?.mode === 'primary' ? 'primary' : data?.mode === 'enabled' ? 'enabled' : 'off'
      const checkedSession = mode === 'primary' ? target : null
      let available = false
      const token = account.getSnapshot().token
      if (checkedSession && token) {
        available = await fetch(checkedSession, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store',
          signal: controller.signal }).then(result => {
          void result.body?.cancel()
          return result.ok
        }).catch(() => false)
      }
      if (!controller.signal.aborted) setRelease({ generation, mode, checkedSession, sessionAvailable: available })
    }
    void checkRelease().catch(() => {
      if (!controller.signal.aborted) setRelease({
        generation, mode: 'off', checkedSession: null, sessionAvailable: false,
      })
    })
    return () => controller.abort()
  }, [account, forceLegacy, generation, route.hash, secondary, target])

  if (!release || release.generation !== generation) return <p role="status">正在连接灵网</p>
  const { mode, checkedSession, sessionAvailable } = release
  if (mode === 'primary' && target && target !== checkedSession) return <p role="status">正在连接灵网</p>
  const useLingnet2 = mode !== 'off' && (secondary || (mode === 'primary' && !forceLegacy && (!target || sessionAvailable) &&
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
