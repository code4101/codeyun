import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import './annotationDialog.css'

export function AnnotationDialog({ title, name, descriptionId, close, width, centered = false, headerAction, footer, children }: {
  title: string
  name?: string
  descriptionId?: string
  close: () => void
  width?: number | string
  centered?: boolean
  headerAction?: ReactNode
  footer?: ReactNode
  children: ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const clickedBackdrop = useRef(false)
  const titleId = useId()

  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    const focus = element?.querySelector<HTMLElement>('[data-dialog-default]') ?? heading.current
    focus?.focus({ preventScroll: true })
    return () => element?.close()
  }, [])

  return createPortal(<dialog ref={dialog} aria-labelledby={titleId} aria-describedby={descriptionId}
    data-annotation-dialog={name}
    className={centered ? 'annotation-dialog annotation-dialog-centered' : 'annotation-dialog'}
    onCancel={event => { event.preventDefault(); close() }}
    onPointerDown={event => { clickedBackdrop.current = event.target === event.currentTarget }}
    onClick={event => {
      if (clickedBackdrop.current && event.target === event.currentTarget) close()
      clickedBackdrop.current = false
    }}>
    <section className="annotation-dialog-box" style={{ width }}>
      <header className="annotation-dialog-header">
        <h2 id={titleId} ref={heading} tabIndex={-1}>{title}</h2>
        {headerAction}
        <button type="button" aria-label="Close this dialog" className="annotation-dialog-close" onClick={close}>
          <svg viewBox="0 0 1024 1024" aria-hidden="true">
            <path fill="currentColor" d="M764.288 214.592 512 466.88 259.712 214.592a31.936 31.936 0 0 0-45.12 45.12L466.752 512 214.528 764.224a31.936 31.936 0 1 0 45.12 45.184L512 557.184l252.288 252.288a31.936 31.936 0 0 0 45.12-45.12L557.12 512.064l252.288-252.352a31.936 31.936 0 1 0-45.12-45.184z" />
          </svg>
        </button>
      </header>
      <div className="annotation-dialog-body">{children}</div>
      {footer && <footer className="annotation-dialog-footer">{footer}</footer>}
    </section>
  </dialog>, document.body)
}
