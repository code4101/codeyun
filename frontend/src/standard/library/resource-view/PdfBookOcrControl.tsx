import React, { useLayoutEffect, useRef, useState } from 'react'
import { isAxiosError } from 'axios'
import { controlPdfBookOcrJob, fetchPdfBookOcrJob, type PdfBookOcrJob } from '@/api/pdfDocuments'
import './pdfBookOcrControl.css'

interface Props {
  pdfId: number
  revision: string
  active: boolean
  canControl: boolean
}

interface Snapshot {
  job: PdfBookOcrJob | null
  busy: boolean
  error: string
}

const EMPTY: Snapshot = { job: null, busy: false, error: '' }
const POLL_INTERVAL = 15_000

/** The server owns the OCR task. Only progress reads and timers follow panel visibility. */
function createSession(pdfId: number, publish: (snapshot: Snapshot) => void) {
  let snapshot = EMPTY
  let active = false
  let disposed = false
  let read: AbortController | undefined
  let timer: number | undefined

  function update(patch: Partial<Snapshot>) {
    snapshot = { ...snapshot, ...patch }
    if (active) publish(snapshot)
  }

  function stopMonitoring() {
    window.clearTimeout(timer)
    read?.abort()
    read = undefined
  }

  function schedule() {
    window.clearTimeout(timer)
    if (active && !snapshot.busy && snapshot.job?.status === 'running') {
      timer = window.setTimeout(() => { void load() }, POLL_INTERVAL)
    }
  }

  async function load() {
    if (!active || snapshot.busy || read) return
    const controller = new AbortController()
    read = controller
    try {
      const result = await fetchPdfBookOcrJob(pdfId, controller.signal)
      if (!controller.signal.aborted) update({ job: result, error: '' })
    } catch {
      if (!controller.signal.aborted) update({ error: '进度暂不可用' })
    } finally {
      if (read === controller) {
        read = undefined
        schedule()
      }
    }
  }

  return {
    setActive(next: boolean) {
      if (active === next) return
      active = next
      if (!active) {
        stopMonitoring()
        return
      }
      // Keep the pending command locked across close/reopen, and refresh after an ordinary reopen.
      if (!snapshot.busy) update(EMPTY)
      else publish(snapshot)
      void load()
    },
    async control() {
      const { job, busy } = snapshot
      if (!active || busy || !job || job.status === 'completed') return
      const action = job.status === 'running' ? 'pause' : job.status === 'paused' ? 'resume' : 'start'
      stopMonitoring()
      update({ busy: true, error: '' })
      try {
        const result = await controlPdfBookOcrJob(pdfId, action)
        if (!disposed) update({ job: result })
      } catch (error) {
        const detail: unknown = isAxiosError(error) ? error.response?.data?.detail : undefined
        if (!disposed) update({ error: typeof detail === 'string' && detail ? detail : '操作失败，请重试' })
      } finally {
        if (!disposed) {
          update({ busy: false })
          schedule()
        }
      }
    },
    dispose() {
      disposed = true
      active = false
      stopMonitoring()
    },
  }
}

export function PdfBookOcrControl({ pdfId, revision, active, canControl }: Props) {
  const [snapshot, setSnapshot] = useState(EMPTY)
  const session = useRef<ReturnType<typeof createSession> | null>(null)

  useLayoutEffect(() => {
    setSnapshot(EMPTY)
    const current = createSession(pdfId, setSnapshot)
    session.current = current
    return () => {
      current.dispose()
      session.current = null
    }
  }, [pdfId, revision])

  useLayoutEffect(() => {
    session.current?.setActive(active)
  }, [pdfId, revision, active])

  const { job, busy, error } = snapshot
  const status = job?.status
  const label = status === 'running' ? '暂停 OCR' : status === 'paused' ? '继续 OCR'
    : status === 'failed' ? '重试未完成页' : '全书 OCR'
  const suffix = status === 'paused' ? ' · 已暂停' : job?.status === 'failed' ? ` · ${job.failed} 页失败`
    : status === 'completed' ? ' · 完成' : ''

  return <section className="book-ocr-control" aria-label="全书 OCR 任务">
    <p className="book-ocr-description">后台逐页识别，自动跳过已有结果。关闭此面板后任务仍会继续。</p>
    {canControl && status !== 'completed' && <button type="button" disabled={!active || busy || !job}
      onClick={() => { void session.current?.control() }}
      title="后台逐页识别，自动跳过已有结果；暂停会在当前页结束后生效">{label}</button>}
    {job && status !== 'idle' && <div className="book-ocr-progress">
      <progress value={job.completed} max={job.total || 1} aria-label="全书 OCR 进度" />
      <span>{job.completed} / {job.total}{suffix}</span>
    </div>}
    {error ? <span className="book-ocr-error" role="status">{error}</span>
      : !job && <span role="status">正在读取进度…</span>}
  </section>
}
