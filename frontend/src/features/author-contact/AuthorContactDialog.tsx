import React, { useEffect, useId, useRef, useSyncExternalStore } from 'react'

import { closeAuthorContact, getAuthorContactVisibility, subscribeAuthorContact } from './useAuthorContact'
import './authorContactDialog.css'

export function AuthorContactDialog() {
  const dialogRef = useRef<HTMLDialogElement>(null)
  const titleId = useId()
  const visible = useSyncExternalStore(subscribeAuthorContact, getAuthorContactVisibility)

  useEffect(() => {
    const dialog = dialogRef.current
    if (!visible || !dialog) return
    dialog.showModal()
    return () => dialog.close()
  }, [visible])

  return (
    <dialog
      ref={dialogRef}
      className="author-contact-dialog"
      aria-labelledby={titleId}
      onCancel={event => {
        event.preventDefault()
        closeAuthorContact()
      }}
      onClick={event => {
        if (event.target !== event.currentTarget) return
        const bounds = event.currentTarget.getBoundingClientRect()
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) closeAuthorContact()
      }}
    >
      <header>
        <h2 id={titleId}>联系作者</h2>
        <button type="button" autoFocus aria-label="关闭" onClick={closeAuthorContact}>×</button>
      </header>
      <p>欢迎微信交流：<strong>18850340559</strong>。</p>
    </dialog>
  )
}
