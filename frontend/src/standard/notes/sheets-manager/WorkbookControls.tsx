import React, { useEffect, useRef, type CSSProperties, type FormEvent, type KeyboardEvent, type ReactNode, type RefObject } from 'react'
import { createPortal } from 'react-dom'

export type WorkbookCommand = { label: string; action: () => void; disabled?: boolean; danger?: boolean }
export type WorkbookPopup = { x: number; y: number; commands: WorkbookCommand[] }

export function WorkbookMenu({ popup, dismiss }: { popup: WorkbookPopup; dismiss: () => void }) {
  const root = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    root.current?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus()
    function outside(event: PointerEvent) { if (!root.current?.contains(event.target as Node)) dismiss() }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('resize', dismiss)
    // Restore keyboard focus when the target still belongs to the current view.
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', dismiss)
      if (root.current?.contains(document.activeElement)) previous?.focus()
    }
  }, [dismiss])
  function keydown(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === 'Escape' || event.key === 'Tab') { dismiss(); return }
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
    const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('button:not(:disabled)')]
    if (!buttons.length) return
    event.preventDefault()
    const increment = event.key === 'ArrowDown' ? 1 : buttons.length - 1
    const index = buttons.indexOf(document.activeElement as HTMLButtonElement)
    buttons[(index + increment) % buttons.length]?.focus()
  }
  return createPortal(<div ref={root} role="menu" className="workbook-popup"
    style={{ left: Math.max(4, Math.min(popup.x, window.innerWidth - 200)), top: Math.max(4, Math.min(popup.y, window.innerHeight - Math.min(360, popup.commands.length * 32 + 12))) }}
    onKeyDown={keydown} onContextMenu={event => event.preventDefault()}>
    {popup.commands.map(command => <button type="button" role="menuitem" key={command.label} className={command.danger ? 'danger' : undefined}
      disabled={command.disabled} onClick={() => { dismiss(); command.action() }}>{command.label}</button>)}
  </div>, document.body)
}

export function WorkbookDialog({
  title, close, busy, children, onSubmit, className = '', dismissOnBackdrop = false, header, dialogRef, style,
}: {
  title: string
  close: () => void
  busy: boolean
  children: ReactNode
  onSubmit: (event: FormEvent<HTMLFormElement>) => void
  className?: string
  dismissOnBackdrop?: boolean
  header?: ReactNode
  dialogRef?: RefObject<HTMLDialogElement | null>
  style?: CSSProperties
}) {
  const localDialog = useRef<HTMLDialogElement>(null)
  const dialog = dialogRef ?? localDialog
  const startedOutside = useRef(false)
  useEffect(() => { if (!dialog.current?.open) dialog.current?.showModal() }, [dialog])
  function isBackdrop(event: React.MouseEvent<HTMLDialogElement>) {
    if (event.target !== event.currentTarget) return false
    const bounds = event.currentTarget.getBoundingClientRect()
    return event.clientX < bounds.left || event.clientX > bounds.right
      || event.clientY < bounds.top || event.clientY > bounds.bottom
  }
  return <dialog ref={dialog} style={style} className={className ? `workbook-dialog ${className}` : 'workbook-dialog'} aria-label={title}
    onCancel={event => { event.preventDefault(); if (!busy) close() }}
    onPointerDown={event => { startedOutside.current = isBackdrop(event) }}
    onClick={event => { if (dismissOnBackdrop && startedOutside.current && isBackdrop(event) && !busy) close() }}>
    <form onSubmit={onSubmit}>{header ?? <h2>{title}</h2>}{children}</form>
  </dialog>
}

export function WorkbookTabs({ tabs, active, select, close, move, label, busy }: {
  tabs: Array<{ id: string; title: string; closable?: boolean; movable?: boolean; menu?: WorkbookCommand[] }>
  active: string
  select: (id: string) => void
  close?: (id: string) => void
  move?: (id: string, before: string) => void
  label: string
  busy: boolean
}) {
  const dragged = useRef('')
  const root = useRef<HTMLDivElement>(null)
  const [menu, setMenu] = React.useState<WorkbookPopup | null>(null)
  const dismiss = React.useCallback(() => setMenu(null), [])
  function keydown(event: KeyboardEvent, index: number) {
    const tab = tabs[index]
    if (event.key === 'Delete' && tab?.closable) { event.preventDefault(); close?.(tab.id); return }
    let next: number
    switch (event.key) {
      case 'Home': next = 0; break
      case 'End': next = tabs.length - 1; break
      case 'ArrowLeft': next = (index + tabs.length - 1) % tabs.length; break
      case 'ArrowRight': next = (index + 1) % tabs.length; break
      default: return
    }
    event.preventDefault()
    select(tabs[next]!.id)
    root.current?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[next]?.focus()
  }

  return <div className="workbook-tab-scroll" ref={root} role="tablist" aria-label={label}>
    {tabs.map((tab, index) => <div className="workbook-tab" key={tab.id} draggable={tab.movable && !busy}
      onContextMenu={event => {
        if (!tab.menu?.length || busy) return
        event.preventDefault()
        setMenu({ x: event.clientX, y: event.clientY, commands: tab.menu })
      }}
      onDragStart={event => { dragged.current = tab.id; event.dataTransfer.setData('text/plain', tab.id) }}
      onDragEnd={() => { dragged.current = '' }}
      onDragOver={event => { if (dragged.current && tab.movable) event.preventDefault() }}
      onDrop={event => {
        event.preventDefault()
        if (dragged.current && tab.movable) move?.(dragged.current, tab.id)
        dragged.current = ''
      }}
      onAuxClick={event => { if (event.button === 1 && tab.closable && !busy) { event.preventDefault(); close?.(tab.id) } }}>
      <button type="button" role="tab" aria-selected={active === tab.id} title={tab.title}
        disabled={busy} tabIndex={active === tab.id || (index === 0 && !active) ? 0 : -1}
        onClick={() => select(tab.id)} onKeyDown={event => keydown(event, index)}>{tab.title}</button>
      {tab.closable && <button type="button" disabled={busy} aria-label={`关闭 ${tab.title}`} onClick={() => close?.(tab.id)}>×</button>}
    </div>)}
    {menu && <WorkbookMenu popup={menu} dismiss={dismiss} />}
  </div>
}
