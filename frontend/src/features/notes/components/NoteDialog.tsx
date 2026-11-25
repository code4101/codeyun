import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import './noteDialogs.css'

export function NoteDialog({ title, className, children, actions, busy, onClose }: {
  title: string
  className?: string
  children: ReactNode
  actions?: ReactNode
  busy?: boolean
  onClose?: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const pointerOnBackdrop = useRef(false)
  const titleId = useId()
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  function close() {
    if (!busy) onClose?.()
  }
  return createPortal(<dialog ref={dialog} className={`note-dialog ${className ?? ''}`} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); close() }}
    onPointerDown={event => { pointerOnBackdrop.current = event.target === event.currentTarget }}
    onClick={event => { if (event.target === event.currentTarget && pointerOnBackdrop.current) close() }}>
    <div className="note-dialog-card">
      <header><h2 id={titleId}>{title}</h2>
        {onClose && <button type="button" className="note-dialog-close" aria-label="关闭" disabled={busy} onClick={close}>×</button>}
      </header>
      {children}
      {actions && <footer>{actions}</footer>}
    </div>
  </dialog>, document.body)
}
