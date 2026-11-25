import React, { useId, useSyncExternalStore } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { SchedulerLogList } from '../components/SchedulerLogList'
import type { SchedulerCellHistoryStore } from './cellHistoryStore'
import './schedulerCellHistory.css'

export function SchedulerCellHistory({ history }: { history: SchedulerCellHistoryStore }) {
  const { cells, index, loaded, loading, error } = useSyncExternalStore(history.subscribe, history.getSnapshot)
  const cell = cells[index]
  const heading = useId()
  return <section className="scheduler-cell-history" aria-labelledby={heading} aria-busy={!loaded && loading}>
    <header className="cell-history-toolbar">
      <h3 id={heading}>Cell 日志</h3>
      <div className="cell-history-pager">
        <button type="button" aria-label="较新的 Cell" disabled={index <= 0} onClick={() => history.step(-1)}>‹</button>
        <span>{cell ? index + 1 : 0}/{cells.length}</span>
        <button type="button" aria-label="较早的 Cell" disabled={index + 1 >= cells.length} onClick={() => history.step(1)}>›</button>
      </div>
    </header>
    {error && <p className="cell-history-feedback" role="alert">{error} <button type="button" disabled={loading}
      onClick={() => void history.refresh()}>重试</button></p>}
    {cell && <div className="cell-history-code">
      <div className="cell-history-meta"><strong>{cell.title}</strong><span>{cell.started_at} - {cell.ended_at}</span></div>
      <CatalogViewport label="Cell 源码" className="cell-history-source"><pre>{cell.source}</pre></CatalogViewport>
    </div>}
    {cell && cell.entries.length > 0 && <SchedulerLogList rows={cell.entries} label="Cell 日志条目" className="cell-history-list" />}
    {!error && !cell?.entries.length && <p className="cell-history-feedback" role="status">
      {loading ? '正在读取 Cell 日志' : '暂无 Cell 日志'}
    </p>}
  </section>
}
