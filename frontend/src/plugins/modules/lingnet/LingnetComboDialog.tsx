import React, { createContext, useContext, useLayoutEffect, useRef } from 'react'
import { ComboScroll } from './ComboScroll'

export const ComboFeedback = createContext({ error: '', notice: '' })

export function LingnetComboDialog({ title, close, children }: {
  title: string; close: () => void; children: React.ReactNode
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const feedback = useContext(ComboFeedback)
  useLayoutEffect(() => { if (!dialog.current?.open) dialog.current?.showModal() }, [])
  return <dialog ref={dialog} aria-label={title} className="lingnet-combo-dialog"
    onClose={close} onClick={event => { if (event.target === event.currentTarget) close() }}>
    <ComboScroll className="combo-dialog-body">
      <header><h3>{title}</h3><button type="button" aria-label="关闭" onClick={close}>×</button></header>
      {feedback.error && <p role="alert">{feedback.error}</p>}
      {feedback.notice && <p role="status">{feedback.notice}</p>}
      {children}
    </ComboScroll>
  </dialog>
}
