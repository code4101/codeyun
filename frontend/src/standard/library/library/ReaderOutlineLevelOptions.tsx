import React, { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import './readerNavigation.css'

interface Props {
  level: number
  onSelect: (level: number) => void
}

const levels = [0, 1, 2, 3, 4]

export function ReaderOutlineLevelOptions({ level, onSelect }: Props) {
  const trigger = useRef<HTMLButtonElement>(null)
  const submenu = useRef<HTMLDivElement>(null)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const [open, setOpen] = useState<'hover' | 'keyboard' | null>(null)
  const cancelClose = () => clearTimeout(timer.current)

  useEffect(() => cancelClose, [])
  useLayoutEffect(() => {
    const menu = submenu.current
    const anchor = trigger.current?.getBoundingClientRect()
    if (!open || !menu || !anchor) return
    const { width, height } = menu.getBoundingClientRect()
    const right = anchor.right + 4
    const left = right + width + 4 <= window.innerWidth ? right : anchor.left - width - 4
    menu.style.left = `${Math.max(4, left)}px`
    menu.style.top = `${Math.max(4, Math.min(anchor.top, window.innerHeight - height - 4))}px`
    if (open === 'keyboard') menu.querySelector<HTMLButtonElement>('[aria-checked="true"]')?.focus()
  }, [open])

  function close() {
    cancelClose()
    setOpen(null)
    trigger.current?.focus()
  }

  function submenuKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' || event.key === 'ArrowLeft') {
      event.preventDefault()
      event.stopPropagation()
      close()
    } else if (['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      event.preventDefault()
      event.stopPropagation()
      const buttons = Array.from(event.currentTarget.querySelectorAll('button'))
      const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
        : (index + (event.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length
      buttons[next]?.focus()
    }
  }

  return <div className="outline-level-options"
    onMouseEnter={() => { cancelClose(); setOpen(current => current ?? 'hover') }}
    onMouseLeave={() => { timer.current = setTimeout(() => setOpen(null), 120) }}>
    <button ref={trigger} type="button" className="outline-level-trigger" role="menuitem" aria-haspopup="menu"
      aria-expanded={Boolean(open)} onClick={() => { cancelClose(); setOpen('keyboard') }}
      onKeyDown={event => {
        if (event.key !== 'ArrowRight' && !(event.key === 'Escape' && open)) return
        event.preventDefault()
        event.stopPropagation()
        if (event.key === 'Escape') close()
        else { cancelClose(); setOpen('keyboard') }
      }}>
      大纲起始层级<span aria-hidden="true">›</span>
    </button>
    {open && <div ref={submenu} className="outline-level-submenu" role="menu" aria-label="大纲起始层级"
      onMouseEnter={cancelClose} onKeyDown={submenuKey}>
      {levels.map(option => <button key={option} type="button" role="menuitemradio" aria-checked={level === option}
        onClick={() => { cancelClose(); setOpen(null); onSelect(option) }}>
        <span aria-hidden="true">{level === option ? '●' : '○'}</span>{option ? `${option} 级` : '自动'}
      </button>)}
    </div>}
  </div>
}
