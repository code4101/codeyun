import React, { useLayoutEffect } from 'react'
import { useNoteFieldPopover } from './useNoteFieldPopover'
import { getNoteFormConfig, getOrderedNoteForms } from '../nodeConfig'
import { NoteFormIcon } from './NoteVisuals'
import './notePropertyFields.css'

export interface NoteFormSelectorProps {
  value?: string | null
  label?: string
  showLabel?: boolean
  appearance?: 'node' | 'field' | 'inline'
  disabled?: boolean
  onChange: (value: string) => void
}

export function NoteFormSelector({ value, label = '形态', showLabel, appearance, disabled, onChange }: NoteFormSelectorProps) {
  const { id: popupId, trigger, panel: popup, content: options, open, setOpen, close } = useNoteFieldPopover(disabled)
  const selected = getNoteFormConfig(value)

  useLayoutEffect(() => {
    if (!open) return
    const initial = popup.current?.querySelector<HTMLButtonElement>('[aria-checked=true]')
      ?? popup.current?.querySelector<HTMLButtonElement>('[role=menuitemradio]')
    initial?.focus({ preventScroll: true })
  }, [open, popup])

  return <div className="note-form-selector" data-appearance={appearance}>
    {showLabel && <span className="note-property-label">{label}:</span>}
    <button ref={trigger} type="button" className="note-form-trigger" disabled={disabled} title={selected.label}
      aria-label={`${label}：${selected.label}`} aria-haspopup="menu" aria-expanded={open} aria-controls={popupId}
      popoverTarget={popupId}>
      <NoteFormIcon form={selected.id} /><span>{selected.label}</span>
      <span className="note-property-chevron" aria-hidden="true" />
    </button>
    <div ref={popup} id={popupId} className="note-field-popover" popover="auto" role="menu" aria-label={label}
      onToggle={event => setOpen(event.newState === 'open')} onKeyDown={event => {
        if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
        const items = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button')]
        const current = items.indexOf(document.activeElement as HTMLButtonElement)
        const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1
          : (current + items.length + (event.key === 'ArrowUp' ? -1 : 1)) % items.length
        event.preventDefault()
        items[next]?.focus()
      }}>
      <div ref={options} className="note-form-options">
        {getOrderedNoteForms().map(form => <button key={form.id} type="button" role="menuitemradio"
          aria-checked={form.id === selected.id} tabIndex={-1} onClick={() => {
            if (disabled) return
            close()
            onChange(form.id)
          }}><NoteFormIcon form={form.id} />{form.label}</button>)}
      </div>
    </div>
  </div>
}
