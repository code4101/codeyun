import React, { useId, useLayoutEffect, useRef, type CSSProperties, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'
import { useScrollTail } from '@/components/useScrollTail'
import './freebillDialog.css'

export function FreebillDialog({ title, close, width, children, footer, dialogRef, className, busy = false }: {
  title: string
  close: () => void
  width?: number
  children: ReactNode
  footer?: ReactNode
  dialogRef?: RefObject<HTMLDialogElement | null>
  className?: string
  busy?: boolean
}) {
  const localDialog = useRef<HTMLDialogElement>(null)
  const dialog = dialogRef ?? localDialog
  const heading = useRef<HTMLHeadingElement>(null)
  const pointerOnBackdrop = useRef(false)
  const scroll = useScrollTail('y')
  const titleId = useId()

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    heading.current?.focus({ preventScroll: true })
    return () => element?.close()
  }, [dialog])

  function outside(event: React.MouseEvent<HTMLDialogElement>) {
    if (event.target !== event.currentTarget) return false
    const bounds = event.currentTarget.getBoundingClientRect()
    return event.clientX < bounds.left || event.clientX > bounds.right
      || event.clientY < bounds.top || event.clientY > bounds.bottom
  }

  return createPortal(<dialog ref={dialog} aria-labelledby={titleId}
    className={className ? `freebill-dialog ${className}` : 'freebill-dialog'}
    style={width === undefined ? undefined : { '--freebill-dialog-width': `${width}px` } as CSSProperties}
    onCancel={event => { event.preventDefault(); if (!busy) close() }}
    onPointerDown={event => { pointerOnBackdrop.current = outside(event) }}
    onClick={event => { if (!busy && pointerOnBackdrop.current && outside(event)) close() }}>
    <header className="freebill-dialog-header">
      <h2 ref={heading} tabIndex={-1} id={titleId}>{title}</h2>
      <button className="freebill-dialog-close" type="button" aria-label="关闭此对话框" disabled={busy} onClick={close}>×</button>
    </header>
    <div className="freebill-dialog-body" ref={scroll.frame}>
      <div ref={scroll.body}>{children}</div>
    </div>
    {footer}
  </dialog>, document.body)
}
