import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import './bookshelfDialogs.css'

export function BookshelfDialog({ title, width, busy, error, onClose, actions, children }: {
  title: string
  width: number
  busy?: boolean
  error?: string
  onClose: () => void
  actions: ReactNode
  children: ReactNode
}) {
  const element = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const backdrop = useRef(false)
  useLayoutEffect(() => {
    const dialog = element.current
    dialog?.showModal()
    return () => dialog?.close()
  }, [])
  const close = () => { if (!busy) onClose() }
  return <dialog ref={element} className="bookshelf-react-dialog" aria-labelledby={titleId}
    style={{ width: `min(${width}px, calc(100vw - 32px))` }} aria-busy={busy || undefined}
    onCancel={event => { event.preventDefault(); close() }}
    onPointerDown={event => {
      event.stopPropagation()
      backdrop.current = event.target === event.currentTarget
    }}
    onClick={event => {
      if (backdrop.current && event.target === event.currentTarget) close()
    }}>
    <div className="bookshelf-dialog-body">
      <header>
        <h2 id={titleId}>{title}</h2>
        <button type="button" aria-label="关闭对话框" disabled={busy} onClick={close}>×</button>
      </header>
      {children}
      {error && <p role="alert" className="bookshelf-dialog-error">{error}</p>}
      <footer>{actions}</footer>
    </div>
  </dialog>
}
