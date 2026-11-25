import React, { useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { SchedulerLogList } from '../components/SchedulerLogList'
import { useSchedulerLogs } from './useSchedulerLogs'
import './schedulerLogs.css'

function param(value: string | (string | null)[] | null | undefined) {
  return (typeof value === 'string' ? value : value?.[0]) || ''
}

export default function FanxiuSchedulerLogRoute({ account, route, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token) return null
  const { query } = route
  const entryId = param(query.entry_id)
  const scope = param(query.scope)
  const itemId = param(query.item_id)
  const subtaskId = param(query.subtask_id)
  const title = param(query.title) || itemId || '日志'
  const back = () => navigation.push(entryId
    ? `/fanxiu/kernel-scheduler?${new URLSearchParams({ entry_id: entryId })}` : '/fanxiu/kernel-scheduler')
  return <SchedulerLogs key={JSON.stringify([account.getGeneration(), scope, itemId, subtaskId])}
    scope={scope} itemId={itemId} subtaskId={subtaskId} title={title} back={back} />
}

function SchedulerLogs({ scope, itemId, subtaskId, title, back }: {
  scope: string; itemId: string; subtaskId: string; title: string; back: () => void
}) {
  const { rows, loading, loaded, error, refresh } = useSchedulerLogs(scope, itemId, subtaskId)
  const scopeText = scope === 'guard' ? '守护' : scope === 'job' ? '作业' : '运行'
  return <section className="scheduler-log-page">
    <header className="scheduler-log-header">
      <button type="button" onClick={back}>返回</button>
      <div><h1>{title}</h1><p>{scopeText} · {itemId || '-'} · {rows.length} 条</p></div>
    </header>
    <div className="scheduler-log-main" aria-busy={!loaded && loading}>
      {!loaded && <p role="status">正在读取日志</p>}
      {error && <p role="alert">{error} <button type="button" disabled={loading} onClick={() => void refresh()}>重试</button></p>}
      {rows.length > 0 && <SchedulerLogList rows={rows} label="调度日志" />}
      {loaded && !error && !rows.length && <p className="scheduler-log-empty">暂无日志</p>}
    </div>
  </section>
}

