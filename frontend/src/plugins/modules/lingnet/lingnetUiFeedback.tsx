import React from 'react'
import { createPortal } from 'react-dom'
import { createRoot, type Root } from 'react-dom/client'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import type { Confirmation, LingnetUiFeedback, NoticeTone } from '@lingnet/uiFeedbackTypes'
import './lingnetUiFeedback.css'

type Notice = { id: number; tone: NoticeTone; message: string; target?: HTMLElement; timer: number }
type Pending = { id: number; request: Confirmation; resolve: (accepted: boolean) => void }
const marks = { info: 'i', success: '✓', warning: '!', error: '×' }

function NoticeCard({ tone, message }: Pick<Notice, 'tone' | 'message'>) {
  return <div className={`lingnet-feedback-notice tone-${tone}`} role={tone === 'error' ? 'alert' : 'status'}>
    <span className="lingnet-feedback-icon" aria-hidden="true">{marks[tone]}</span>
    <span>{message}</span>
  </div>
}

function ConfirmDialog({ request, complete }: { request: Confirmation; complete: (accepted: boolean) => void }) {
  return <AccessDialog title={request.title} className="lingnet-feedback-dialog" closeLabel="关闭确认窗口"
    onClose={() => complete(false)} actions={<>
      <button type="button" onClick={() => complete(false)}>取消</button>
      <button type="button" autoFocus className="access-dialog-primary" onClick={() => complete(true)}>{request.confirmText}</button>
    </>}>
    <div className="lingnet-feedback-message">
      {request.warning && <span className="lingnet-feedback-icon" aria-hidden="true">!</span>}
      <p>{request.message}</p>
    </div>
  </AccessDialog>
}

/** Own the transient UI for one mounted Lingnet or paper conversation. */
export function createLingnetUiFeedback(signal: AbortSignal): LingnetUiFeedback & { dispose(): void } {
  let host: HTMLDivElement | undefined
  let root: Root | undefined
  let disposed = false
  let nextId = 0
  let notices: Notice[] = []
  const confirmations: Pending[] = []

  function render() {
    if (disposed) return
    if (!root) {
      if (!notices.length && !confirmations.length) return
      host = document.createElement('div')
      document.body.append(host)
      root = createRoot(host)
    }
    const groups = new Map<HTMLElement | undefined, Notice[]>()
    for (const notice of notices) {
      if (notice.target && !notice.target.isConnected) continue
      const group = groups.get(notice.target) ?? []
      group.push(notice)
      groups.set(notice.target, group)
    }
    const pending = confirmations[0]
    root.render(<>
      {pending && <ConfirmDialog key={pending.id} request={pending.request} complete={accepted => {
        if (confirmations[0] !== pending) return
        confirmations.shift()
        render()
        pending.resolve(accepted)
      }} />}
      {[...groups].map(([target, group]) => createPortal(
        <div className="lingnet-feedback-notices">{group.map(({ id, tone, message }) => <NoticeCard key={id} tone={tone} message={message} />)}</div>,
        target ?? document.body, group[0].id,
      ))}
    </>)
  }

  function dispose() {
    if (disposed) return
    disposed = true
    signal.removeEventListener('abort', dispose)
    for (const notice of notices) window.clearTimeout(notice.timer)
    notices = []
    for (const pending of confirmations.splice(0)) pending.resolve(false)
    queueMicrotask(() => { root?.unmount(); host?.remove() })
  }

  if (signal.aborted) dispose()
  else signal.addEventListener('abort', dispose, { once: true })
  return {
    notify(tone, message, target) {
      if (disposed) return
      const id = ++nextId
      const timer = window.setTimeout(() => {
        notices = notices.filter(notice => notice.id !== id)
        render()
      }, 3000)
      notices.push({ id, tone, message, target, timer })
      render()
    },
    confirm(request) {
      if (disposed) return Promise.resolve(false)
      return new Promise(resolve => {
        confirmations.push({ id: ++nextId, request, resolve })
        render()
      })
    },
    dispose,
  }
}
