import React, { useEffect, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { sessionUserId } from './sessionIdentity'
import './graphRoute.css'

export default function ProjectGraphRoute(services: ReactRouteServices) {
  const { account } = services
  const profile = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const owner = profile.token && (profile.user?.id ?? sessionUserId(profile.token))
  if (owner) return <GraphRouteWorkspace key={`${generation}:${owner}`} {...services} />
  if (profile.profileFailed) return <p role="alert">连不上服务器。 <button type="button" onClick={() => void account.fetchUserProfile()}>立即重试</button></p>
  return profile.token ? <p role="status">正在加载账号信息…</p> : null
}

function GraphRouteWorkspace(services: ReactRouteServices) {
  const [Workspace, setWorkspace] = useState<typeof import('./GraphWorkspace')['default']>()
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)

  useEffect(() => {
    let current = true
    setError('')
    void import('./GraphWorkspace').then(module => {
      if (current) setWorkspace(() => module.default)
    }).catch(reason => { if (current) setError(String(reason)) })
    return () => { current = false }
  }, [attempt])

  return <div className="graph-route-host" data-graph-react-route>
    {error ? <p role="alert">图文件工作区加载失败：{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : Workspace ? <Workspace {...services} /> : <p role="status">正在加载图文件工作区…</p>}
  </div>
}
