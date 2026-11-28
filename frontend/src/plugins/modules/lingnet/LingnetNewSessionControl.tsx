import React, { useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, type Ref } from 'react'
import { createPortal } from 'react-dom'
import type { ChatInfo } from '@lingnet/apiClient'
import '@lingnet/harnessColors.css'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetNewSessionControl.css'

type Backend = Pick<ChatInfo, 'id' | 'label' | 'available'>
export interface NewSessionControlHandle { close(): void }
const shortLabels: Record<string, string> = { 'claude-code': 'CC', codex: 'CX', dsh: 'DS' }
const menuLabel = '选择新会话类型'

export default function LingnetNewSessionControl({ choice, backends, active = true, ref, onOpen, onSelect, onCreate }: {
  choice: string; backends: readonly Backend[]; active?: boolean; ref?: Ref<NewSessionControlHandle>
  onOpen?(): void; onSelect(id: string): void; onCreate(id: string): void
}) {
  const id = useId()
  const root = useRef<HTMLSpanElement>(null)
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const openingFocus = useRef<'first' | 'last'>('first')
  const [open, setOpen] = useState(false)
  const visible = active && open
  const selected = backends.find(item => item.id === choice && item.available)
  const rows = () => [...(surface.current?.querySelectorAll<HTMLButtonElement>('[role=menuitemradio]:not(:disabled)') ?? [])]
  useConversationPopover(visible, anchor, surface, 'bottom', arrow, 'fixed')
  useImperativeHandle(ref, () => ({ close: () => setOpen(false) }), [])

  useEffect(() => { if (!active) setOpen(false) }, [active])
  useLayoutEffect(() => {
    if (!visible) return
    const frame = requestAnimationFrame(() => {
      const buttons = rows()
      const initial = buttons[openingFocus.current === 'last' ? buttons.length - 1 : 0] ?? surface.current
      initial?.focus({ preventScroll: true })
    })
    function outside(event: Event) {
      if (event.target instanceof Node && !root.current?.contains(event.target) && !surface.current?.contains(event.target)) {
        setOpen(false)
      }
    }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => !entry.isIntersecting)) setOpen(false)
    })
    if (anchor.current) observer.observe(anchor.current)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('focusin', outside)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('focusin', outside)
    }
  }, [visible])

  function openMenu(focus: 'first' | 'last' = 'first') {
    if (!active) return
    openingFocus.current = focus
    setOpen(true)
    onOpen?.()
    if (visible) {
      const buttons = rows()
      buttons[focus === 'last' ? buttons.length - 1 : 0]?.focus({ preventScroll: true })
    }
  }
  function closeAndFocus() {
    setOpen(false)
    anchor.current?.focus({ preventScroll: true })
  }
  function dismissOnEscape(event: React.KeyboardEvent) {
    if (event.key !== 'Escape') return false
    event.preventDefault()
    event.stopPropagation()
    closeAndFocus()
    return true
  }
  function menuKey(event: React.KeyboardEvent<HTMLDivElement>) {
    if (dismissOnEscape(event)) return
    if (event.key === 'Tab') {
      closeAndFocus()
      return
    }
    if (!['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) return
    event.preventDefault()
    const buttons = rows()
    if (!buttons.length) return
    const current = buttons.indexOf(document.activeElement as HTMLButtonElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? buttons.length - 1
      : (current + (event.key === 'ArrowUp' ? buttons.length - 1 : 1)) % buttons.length
    buttons[next]?.focus()
  }

  return <span ref={root} className={`new-session${selected ? ` ai-${selected.id}` : ''}`}
    onClick={event => event.stopPropagation()} onDoubleClick={event => event.stopPropagation()}
    onKeyDown={event => { if (visible) dismissOnEscape(event) }}
    onContextMenu={event => { event.preventDefault(); event.stopPropagation(); openMenu() }}>
    <button type="button" className="new-session-create" disabled={!active || !selected}
      title={selected ? `新建 ${selected.label} 会话；右侧箭头切换类型` : '暂无可用的会话类型'}
      aria-label={selected ? `新建 ${selected.label} 会话` : '新建会话'}
      onClick={() => {
        if (!active || !selected) return
        setOpen(false)
        onCreate(selected.id)
      }}>
      <span aria-hidden="true">＋</span><span>{selected ? shortLabels[selected.id] || selected.label : '新建'}</span>
    </button>
    <button ref={anchor} type="button" className="new-session-choose" disabled={!active}
      title="选择新会话类型（也可右键）" aria-label={menuLabel} aria-haspopup="menu"
      aria-expanded={visible} aria-controls={visible ? id : undefined}
      onClick={() => { if (visible) setOpen(false); else openMenu() }}
      onKeyDown={event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
        event.preventDefault()
        openMenu(event.key === 'ArrowUp' ? 'last' : 'first')
      }}>
      <svg viewBox="0 0 16 16" aria-hidden="true" focusable="false"><path d="m4.5 6.25 3.5 3.5 3.5-3.5" /></svg>
    </button>
    {visible && createPortal(<div ref={surface} className="lingnet-new-session-popup"
      id={id} role="menu" aria-label={menuLabel} tabIndex={-1} onKeyDown={menuKey}>
      <div className="new-session-menu">
        {backends.map(item => <button type="button" key={item.id} role="menuitemradio"
          aria-checked={item.id === selected?.id} disabled={!item.available} className={`ai-${item.id}`}
          tabIndex={-1} onClick={() => {
            closeAndFocus()
            if (active && item.available) onSelect(item.id)
          }}>
          <span aria-hidden="true">{item.id === selected?.id ? '✓' : ''}</span>{item.label}
        </button>)}
      </div>
      <span ref={arrow} className="lingnet-new-session-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(anchor.current))}
  </span>
}
