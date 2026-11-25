import React, { useLayoutEffect, useRef, useState } from 'react'
import './notePropertyFields.css'

export interface InlineNoteValueProps {
  value: string | number | null | undefined
  identity: string
  label: string
  readonly?: boolean
  displayValue?: string
  hint?: string
  validate?: (value: string) => boolean
  inputMode?: 'numeric' | 'decimal' | 'text'
  className?: string
  onCommit: (value: string) => void
  onEdit?: () => void
  onCancel?: () => void
}

export function InlineNoteValue({ value, identity, label, readonly, displayValue, hint, validate, inputMode,
  className, onCommit, onEdit, onCancel }: InlineNoteValueProps) {
  const [draft, setDraft] = useState<string | null>(null)
  const [invalid, setInvalid] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const active = useRef<string | null>(null)
  const editing = draft !== null && active.current === identity && !readonly
  const display = displayValue ?? (value == null || value === '' ? '—' : String(value))

  function cancel() {
    if (active.current === null) return
    active.current = null
    setDraft(null)
    setInvalid(false)
    onCancel?.()
  }

  useLayoutEffect(() => {
    if (active.current !== null && (active.current !== identity || readonly)) cancel()
  }, [identity, readonly])
  useLayoutEffect(() => { if (editing) { input.current?.focus(); input.current?.select() } }, [editing])

  function edit() {
    if (readonly) return
    active.current = identity
    setDraft(value == null ? '' : String(value))
    setInvalid(false)
    onEdit?.()
  }

  function commit(text: string) {
    if (active.current !== identity || readonly) return
    const next = text.trim()
    if (validate && !validate(next)) { setInvalid(true); return }
    // Clear the edit synchronously so Enter and blur cannot both save it.
    active.current = null
    setDraft(null)
    setInvalid(false)
    onCommit(next)
  }

  return <span className={`inline-editable-value${className ? ` ${className}` : ''}${editing ? ' is-editing' : ''}`}>
    {editing ? <input ref={input} className="inline-property-input" type="text" inputMode={inputMode}
      value={draft} aria-label={label} aria-invalid={invalid} style={{ width: `${Math.min(16, Math.max(2, draft!.length))}ch` }}
      onChange={event => { setDraft(event.currentTarget.value); setInvalid(false) }}
      onBlur={event => commit(event.currentTarget.value)} onKeyDown={event => {
        if (event.nativeEvent.isComposing || (event.key !== 'Enter' && event.key !== 'Escape')) return
        event.stopPropagation()
        event.preventDefault()
        if (event.key === 'Escape') cancel()
        else commit(event.currentTarget.value)
      }} /> : <button type="button" className="inline-property-value" disabled={readonly}
      aria-label={`${label}：${display}`} title={hint} onMouseEnter={event => {
        const button = event.currentTarget
        button.title = [button.scrollWidth > button.clientWidth ? display : '', hint].filter(Boolean).join('\n')
      }} onDoubleClick={event => { event.stopPropagation(); edit() }} onKeyDown={event => {
        if (event.key !== 'Enter') return
        event.stopPropagation()
        event.preventDefault()
        edit()
      }}>{display}</button>}
  </span>
}
