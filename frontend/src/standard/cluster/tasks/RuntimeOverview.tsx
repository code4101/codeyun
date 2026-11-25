import React from 'react'
import type { RuntimeItem, RuntimeQueueSnapshot, RuntimeStatusResponse } from '@/api/runtime'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { compareRuntimeJobs, formatRuntimeNextTrigger, getQueueRecordFinishedLabel, getQueueRecordTimeTitle, getRuntimeNextTriggerTitle, runtimeQueueRecordName } from './runtimeDisplay'
import styles from './runtimeRoute.module.css'

function ItemTable({ title, items, entryId, navigate }: {
  title: string; items: RuntimeItem[]; entryId: string; navigate: (target: string) => void
}) {
  return <section aria-label={title}>
    <h2>{title}</h2>
    {items.length ? <div className={styles.tableWrap}>
      <table className={styles.statusTable}>
        <thead><tr><th scope="col">名称</th><th scope="col">执行</th><th scope="col">状态</th><th scope="col">下次触发</th></tr></thead>
        <tbody>{items.map(item => {
          const running = Boolean(item.active || item.status?.running)
          const status = running ? '运行中' : item.status?.queued ? '排队中' : item.source === 'builtin' && item.enabled === false ? '停用' : '待命'
          const target = compatibilityHref({ path: `/cluster/logs/${encodeURIComponent(item.key)}`, query: { entry_id: entryId, source: item.source }, hash: '' })
          return <tr key={item.id}>
            <th scope="row"><a href={target} onClick={event => {
              if (event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return
              event.preventDefault()
              navigate(target)
            }}>{item.title}</a></th>
            <td>{item.source === 'command' ? item.command || '—' : item.description || item.schedule_label || '—'}</td>
            <td><span className={styles.status} data-active={running}>{status}</span></td>
            <td title={getRuntimeNextTriggerTitle(item)}>{formatRuntimeNextTrigger(item) || '—'}</td>
          </tr>
        })}</tbody>
      </table>
    </div> : <p className={styles.empty}>暂无{title}</p>}
  </section>
}

function QueueRecords({ queue }: { queue: RuntimeQueueSnapshot }) {
  if (!queue.running && !queue.pending?.length && !queue.recent?.length) return null
  return <section aria-label="队列记录">
    <h2>队列记录</h2>
    <ul className={styles.queue}>
      {queue.running && <li><span>运行中</span><strong>{runtimeQueueRecordName(queue.running)}</strong></li>}
      {queue.pending?.map(item => <li key={`pending-${item.id}`}><span>等待</span><strong>{runtimeQueueRecordName(item)}</strong></li>)}
      {queue.recent?.map(item => <li key={`recent-${item.id}`}><span title={getQueueRecordTimeTitle(item.finished_at)}>
        {getQueueRecordFinishedLabel(item)}</span><strong>{runtimeQueueRecordName(item)}</strong></li>)}
    </ul>
  </section>
}

export function RuntimeOverview({ runtime, entryId, navigate }: {
  runtime: RuntimeStatusResponse; entryId: string; navigate: (target: string) => void
}) {
  const services = runtime.items.filter(item => item.kind === 'service')
  const jobs = runtime.items.filter(item => item.kind === 'job').sort(compareRuntimeJobs)
  return <div className={styles.overview}>
    {runtime.runner_error && <p role="alert">{runtime.runner_error}</p>}
    <ItemTable title="服务" items={services} entryId={entryId} navigate={navigate} />
    <ItemTable title="作业" items={jobs} entryId={entryId} navigate={navigate} />
    {runtime.queue && <QueueRecords queue={runtime.queue} />}
  </div>
}
