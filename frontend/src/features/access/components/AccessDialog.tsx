import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import './accessDialog.css'

export function AccessDialog({ title, children, actions, onClose, saving, className, closeLabel = '关闭权限设置' }: {
  title: string; children: ReactNode; actions: ReactNode; onClose: () => void; saving?: boolean; closeLabel?: string; className?: string
}) {
  const modal = useRef<HTMLDialogElement>(null)
  const backdrop = useRef(false)
  const titleId = useId()

  useLayoutEffect(() => {
    const element = modal.current
    element?.showModal()
    return () => element?.close()
  }, [])

  function close() { if (!saving) onClose() }

  return <dialog ref={modal} className={className ? `access-dialog ${className}` : 'access-dialog'} aria-labelledby={titleId}
    onCancel={event => { event.preventDefault(); close() }}
    onPointerDown={event => { backdrop.current = event.target === event.currentTarget }}
    onClick={event => { if (backdrop.current && event.target === event.currentTarget) close() }}>
    <div className="access-dialog-card">
      <header><h2 id={titleId}>{title}</h2>
        <button type="button" className="access-dialog-close" aria-label={closeLabel} disabled={saving} onClick={close}>×</button>
      </header>
      {children}
      <footer>{actions}</footer>
    </div>
  </dialog>
}
