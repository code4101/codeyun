import React, { useLayoutEffect, useRef, type ReactNode } from 'react'

export function ArchiveDialog({ label, className, close, children }: {
  label: string; className: string; close: () => void; children: ReactNode
}) {
  const element = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const dialog = element.current
    if (dialog && !dialog.open) dialog.showModal()
  }, [])
  return <dialog ref={element} aria-label={label} className={className}
    onCancel={event => { event.preventDefault(); close() }}
    onClick={event => { if (event.target === event.currentTarget) close() }}>{children}</dialog>
}
