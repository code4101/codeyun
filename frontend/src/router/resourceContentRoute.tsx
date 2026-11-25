import React, { useLayoutEffect, useRef, useState, useSyncExternalStore, type ComponentType } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from './reactRoute'
import type { mountResourceContent } from './mountResourceContent'

type Content = Awaited<ReturnType<typeof mountResourceContent>>
type Loader = (host: HTMLElement, services: ReactRouteServices, signal: AbortSignal) => Promise<Content>

/** One shared-link page can mount an older content widget without changing the application router. */
export function resourceContentRoute(load: Loader): ComponentType<ReactRouteServices> {
  return function SharedResourceRoute(services) {
    const { account } = services
    const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
    return <ContentView key={generation} {...services} />
  }

  function ContentView(services: ReactRouteServices) {
    const host = useRef<HTMLDivElement>(null)
    const mounted = useRef<Content | null>(null)
    const latest = useRef(services)
    latest.current = services
    const [status, setStatus] = useState<{ loading: boolean; error?: string }>({ loading: true })
    const [attempt, retry] = useState(0)
    const { account, navigation, route } = services

    useLayoutEffect(() => {
      if (!host.current) return
      const target = host.current
      const lifetime = new AbortController()
      const generation = account.getGeneration()
      const dispose = () => {
        lifetime.abort()
        mounted.current?.dispose()
        mounted.current = null
      }
      const stop = account.subscribe(() => { if (generation !== account.getGeneration()) dispose() })
      setStatus({ loading: true })
      void load(target, latest.current, lifetime.signal).then(content => {
        if (lifetime.signal.aborted) { content.dispose(); return }
        mounted.current = content
        content.locate(latest.current.route.fullPath)
        setStatus({ loading: false })
      }).catch(reason => {
        if (!lifetime.signal.aborted) setStatus({ loading: false, error: errorMessage(reason) || '页面内容加载失败' })
      })
      return () => { stop(); dispose() }
    }, [account, attempt])
    useLayoutEffect(() => { mounted.current?.locate(route.fullPath) }, [route.fullPath])
    useLayoutEffect(() => navigation.beforeLeave?.(async destination => {
      if (!mounted.current) return true
      const target = new URL(destination, window.location.origin)
      const active = new URL(latest.current.route.fullPath, window.location.origin)
      if (target.pathname === active.pathname && target.searchParams.get('sheet') === active.searchParams.get('sheet')) return true
      try {
        await mounted.current.flush()
        return true
      } catch (reason) {
        setStatus({ loading: false, error: errorMessage(reason) || '工作表尚未保存' })
        return false
      }
    }), [navigation])

    return <>
      {status.loading && <p role="status">正在加载资源…</p>}
      {status.error && <p role="alert">{status.error}{!mounted.current && <button type="button" onClick={() => retry(value => value + 1)}>重试</button>}</p>}
      <div ref={host} style={{ height: '100%', minHeight: 0 }} />
    </>
  }
}
