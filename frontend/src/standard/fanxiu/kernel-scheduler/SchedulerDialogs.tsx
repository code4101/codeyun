import React, { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { FanxiuKernelSchedulerTaskItem, FanxiuSubtaskTreeResponse } from '@/api/fanxiu/scheduler'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { dateTimeInputValue, nextTriggerTitle, taskDispatchLevel, taskStatusText } from './schedulerPresentation'
import { subtaskLeafCount } from './subtaskPresentation'

type Job = FanxiuKernelSchedulerTaskItem

function Modal({ title, close, children, side = false, busy = false }: {
  title: string; close: () => void; children: ReactNode; side?: boolean; busy?: boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  return <dialog ref={dialog} className={`scheduler-dialog ${side ? 'scheduler-drawer' : ''}`} aria-label={title}
    onClose={close} onCancel={event => { if (busy) event.preventDefault() }}>
    <header><h3>{title}</h3>{side && <button type="button" onClick={close}>关闭</button>}</header>
    {children}
  </dialog>
}

export function JobTimeDialog({ job, busy, close, save }: {
  job: Job; busy: boolean; close: () => void; save: (time: string) => Promise<string | null>
}) {
  const [time, setTime] = useState(() => dateTimeInputValue(job.original_next_time || job.next_time || ''))
  const [error, setError] = useState('')
  return <Modal title="执行时间" close={close} busy={busy}>
    <form onSubmit={async event => {
      event.preventDefault()
      const normalized = time.replace('T', ' ')
      if (!normalized) return
      setError('')
      const failure = await save(normalized.length === 16 ? `${normalized}:00` : normalized)
      if (failure) setError(failure)
      else close()
    }}>
      <label>选择执行时间<input type="datetime-local" step={1} required value={time} disabled={busy}
        onChange={event => setTime(event.currentTarget.value)} /></label>
      {error && <p role="alert">{error}</p>}
      <footer>
        <button type="button" disabled={busy} onClick={close}>取消</button>
        <button type="submit" disabled={!time || busy}>{busy ? '正在保存…' : '确定'}</button>
      </footer>
    </form>
  </Modal>
}

export function JobDetailsDialog({ job, tree, loading, close, openLogs, refresh }: {
  job: Job; tree?: FanxiuSubtaskTreeResponse; loading: boolean; close: () => void; openLogs: () => void; refresh: () => void
}) {
  return <Modal title={job.label || '作业详情'} close={close} side>
    <CatalogViewport label="作业详情" className="scheduler-job-detail-body">
      <dl className="job-details">
        <dt>业务状态</dt><dd>{taskStatusText(job) || '—'}</dd>
        <dt>触发说明</dt><dd>{job.trigger_description || '—'}</dd>
        <dt>调度级别</dt><dd>{taskDispatchLevel(job)}级（右键作业可设置）</dd>
        <dt>下次运行</dt><dd>{nextTriggerTitle(job)}</dd>
        <dt>最近结果</dt><dd>{job.last_message || '—'}</dd>
        {tree && <><dt>子任务数量</dt><dd>{subtaskLeafCount(tree.nodes)} 项</dd>
          <dt>事实采集</dt><dd>{tree.fact_captured_at || '—'}</dd></>}
      </dl>
    </CatalogViewport>
    <footer>
      <button type="button" onClick={openLogs}>查看作业日志</button>
      {job.aggregate && <button type="button" onClick={refresh} disabled={loading}>刷新子任务</button>}
    </footer>
  </Modal>
}
