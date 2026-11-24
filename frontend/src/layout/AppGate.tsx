import React, { lazy, Suspense, useEffect, useLayoutEffect, useState, type ReactNode } from 'react'
import type { AppGateState } from '@/router/appGateState'
import './appGate.css'

interface Props {
  state: AppGateState
  isAuthenticated: boolean
  routeError: string
  phase: string
  detail: string
  startedAt: number
  outletPending: boolean
  rootPage?: ReactNode
  mainFrame?: ReactNode
  retryAccess: () => void
  reload: () => void
  goBack: () => void
  goToAccountEntry: () => void
}

function LoadError({ title, detail, action, onRetry }: {
  title: string; detail: string; action: string; onRetry: () => void
}) {
  return <div className="app-route-loading app-route-loading--error" role="alert">
    <div>
      <p className="app-route-loading__title">{title}</p>
      <p className="app-route-loading__text">{detail}</p>
      <button className="app-route-loading__retry" type="button" onClick={onRetry}>{action}</button>
    </div>
  </div>
}

const ForbiddenScreen = lazy(() => import('@/standard/account/forbidden/ForbiddenScreen').catch(() => ({
  default: () => <LoadError title="页面没有加载成功" detail="访问提示加载失败，请重新加载。"
    action="重新加载" onRetry={() => window.location.reload()} />,
})))

export function LoadingElapsed({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(() => performance.now())
  useEffect(() => {
    setNow(performance.now())
    const timer = window.setInterval(() => setNow(performance.now()), 1000)
    return () => window.clearInterval(timer)
  }, [startedAt])
  return <p aria-live="off">总等待 {Math.floor(Math.max(0, now - startedAt) / 1000)} 秒</p>
}

function Loading({ phase, detail, startedAt }: Pick<Props, 'phase' | 'detail' | 'startedAt'>) {
  return <div className="app-route-loading" role="status" aria-live="polite">
    <div className="app-route-loading__mark" aria-hidden="true" />
    <div>
      <p className="app-route-loading__title">CodeYun 正在连接</p>
      <div className="app-route-loading__phase">
        <p className="app-route-loading__text">{phase}</p>
        <LoadingElapsed startedAt={startedAt} />
      </div>
      <div className="app-route-loading__progress" aria-hidden="true" />
      <p className="app-route-loading__meta">{detail}</p>
    </div>
  </div>
}

export function AppGate(props: Props) {
  useLayoutEffect(() => {
    window.dispatchEvent(new Event('codeyun:app-mounted'))
  }, [])

  switch (props.state) {
    case 'route-error':
      return <LoadError title="页面没有加载成功" detail={props.routeError} action="重新加载" onRetry={props.reload} />
    case 'access-error':
      return <LoadError title="暂时无法确认页面访问权限" detail="请检查网络连接后重试。" action="重试" onRetry={props.retryAccess} />
    case 'denied':
      return <div data-page-access="denied">
        <Suspense fallback={<div className="app-route-loading" role="status">正在加载访问提示…</div>}>
          <ForbiddenScreen isAuthenticated={props.isAuthenticated} goBack={props.goBack} goToAccountEntry={props.goToAccountEntry} />
        </Suspense>
      </div>
    case 'allowed':
      if (props.rootPage) return props.rootPage
      if (props.mainFrame && !props.outletPending) return props.mainFrame
      return <Loading phase="正在加载页面资源。" detail={props.detail} startedAt={props.startedAt} />
    case 'loading':
      return <Loading phase={props.phase} detail={props.detail} startedAt={props.startedAt} />
  }
}
