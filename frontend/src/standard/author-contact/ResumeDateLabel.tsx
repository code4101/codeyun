import React, { useLayoutEffect, useRef, useState } from 'react'

export function ResumeDateLabel({ value, label, disabled, onCommit }: {
  value: string; label: string; disabled: boolean; onCommit: (value: string) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  const time = useRef<HTMLTimeElement>(null)
  const editing = useRef(false)
  const restoreFocus = useRef(false)
  const open = draft !== null

  useLayoutEffect(() => {
    if (open) {
      input.current?.focus({ preventScroll: true })
      input.current?.select()
    } else if (restoreFocus.current) {
      restoreFocus.current = false
      time.current?.focus({ preventScroll: true })
    }
  }, [open])

  function edit() {
    if (disabled || editing.current) return
    editing.current = true
    setDraft(value)
  }

  function finish(commit: boolean, focus = false) {
    if (!editing.current || draft === null) return
    editing.current = false
    restoreFocus.current = focus
    setDraft(null)
    const text = draft.trim()
    if (commit && text !== value) onCommit(text)
  }

  return <div className="axis-date">
    {open ? <input ref={input} className="date-input" value={draft} aria-label={label} maxLength={10}
      onChange={event => setDraft(event.target.value)} onBlur={() => finish(true)}
      onKeyDown={event => {
        if (event.nativeEvent.isComposing) return
        if (event.key === 'Enter') { event.preventDefault(); finish(true, true) }
        if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); finish(false, true) }
      }} /> : <time ref={time} tabIndex={0} aria-label={`${label} ${value}`} onDoubleClick={edit} onKeyDown={event => {
      if (event.key === 'Enter' || event.key === 'F2') { event.preventDefault(); edit() }
    }}>{value}</time>}
  </div>
}
