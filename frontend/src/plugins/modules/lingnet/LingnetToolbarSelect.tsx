import React, { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { modelControlWidth } from '@lingnet/chat/modelConfiguration'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetComposerControls.css'

export function LingnetToolbarSelect({ value, options, ariaLabel, className, arrow: showArrow, disabled, onChange }: {
  value: string; options: readonly (readonly [string, string])[]; ariaLabel: string
  className: string; arrow?: boolean; disabled?: boolean; onChange(value: string): void
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const [open, setOpen] = useState(false)
  const [cursor, setCursor] = useState(0)
  const label = options.find(([mode]) => mode === value)?.[1] ?? ''
  const width = modelControlWidth(label, showArrow === true).width

  useEffect(() => { if (disabled) setOpen(false) }, [disabled])

  useConversationPopover(open, anchor, surface, 'bottom-start', arrow)
  useEffect(() => {
    if (!open) return
    function outside(event: PointerEvent) {
      if (!(event.target instanceof Node)) return
      if (!anchor.current?.contains(event.target) && !surface.current?.contains(event.target)) setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [open])
  useEffect(() => {
    if (!open) return
    const menu = list.current
    const option = menu?.children[cursor]
    if (!menu || !option) return
    const visible = menu.getBoundingClientRect()
    const row = option.getBoundingClientRect()
    menu.scrollTop += Math.min(0, row.top - visible.top) + Math.max(0, row.bottom - visible.bottom)
  }, [open, cursor])

  function show() {
    setCursor(Math.max(0, options.findIndex(([mode]) => mode === value)))
    setOpen(true)
  }

  function select(index: number) {
    const option = options[index]
    if (option && option[0] !== value) onChange(option[0])
    setOpen(false)
  }

  function keyboard(event: React.KeyboardEvent<HTMLButtonElement>) {
    if (event.nativeEvent.isComposing || !options.length) return
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      if (open) setCursor(index => (index + (event.key === 'ArrowDown' ? 1 : options.length - 1)) % options.length)
      else show()
    } else if (open) {
      if (event.key === 'Tab') { setOpen(false); return }
      if (!['Escape', 'Enter', ' ', 'Home', 'End'].includes(event.key)) return
      event.preventDefault()
      event.stopPropagation()
      if (event.key === 'Escape') setOpen(false)
      else if (event.key === 'Enter' || event.key === ' ') select(cursor)
      else setCursor(event.key === 'Home' ? 0 : options.length - 1)
    }
  }

  return <>
    <button ref={anchor} className={`lingnet-toolbar-select ${className}`} style={{ width }}
      type="button" role="combobox" aria-label={ariaLabel} aria-haspopup="listbox" aria-expanded={open}
      aria-controls={open ? id : undefined} aria-activedescendant={open && options[cursor] ? `${id}-${cursor}` : undefined}
      disabled={disabled || !options.length} onBlur={() => setOpen(false)} onKeyDown={keyboard}
      onClick={() => { if (open) setOpen(false); else show() }}>{label}
      {showArrow && <svg className="lingnet-select-caret" viewBox="0 0 16 16" aria-hidden="true"><path d="m4 6 4 4 4-4" /></svg>}
    </button>
    {open && createPortal(<div ref={surface} className="lingnet-composer-popover lingnet-permission-options" style={{ minWidth: width }}>
      <ul id={id} ref={list} role="listbox" aria-label={ariaLabel}>
        {options.map(([mode, text], index) => <li id={`${id}-${index}`} key={mode} role="option"
          aria-selected={mode === value} data-highlighted={index === cursor}
          onPointerMove={() => setCursor(index)} onMouseDown={event => event.preventDefault()}
          onClick={() => select(index)}>{text}</li>)}
      </ul>
      <span ref={arrow} className="lingnet-composer-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(anchor.current))}
  </>
}
