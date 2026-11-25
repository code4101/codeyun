import React, { useEffect, useRef, useState } from 'react'
import type { WorkspaceMenuItem } from './workspaceMenu'
import './workspaceCommands.css'

export function WorkspaceCommands({ items, select }: { items: WorkspaceMenuItem[]; select: (id: string) => void }) {
  const root = useRef<HTMLElement>(null)
  const [open, setOpen] = useState('')
  useEffect(() => {
    if (!open) return
    function dismiss(event: PointerEvent) {
      if (event.target instanceof Node && !root.current?.contains(event.target)) setOpen('')
    }
    window.addEventListener('pointerdown', dismiss)
    return () => window.removeEventListener('pointerdown', dismiss)
  }, [open])

  function entries(items: WorkspaceMenuItem[]) {
    return items.map(item => item.separator ? <hr key={item.id} />
      : item.children?.length ? <details key={item.id}>
        <summary>{item.label}</summary>
        <div>{entries(item.children)}</div>
      </details> : <button key={item.id} type="button" disabled={item.disabled} title={item.disabledReason}
        onClick={() => { setOpen(''); select(item.id) }}>{item.label}</button>)
  }
  return <nav ref={root} className="react-workspace-commands" aria-label="工作区菜单" onKeyDown={event => {
    if (event.key !== 'Escape' || !open) return
    setOpen('')
    root.current?.querySelector<HTMLElement>('[aria-expanded=true]')?.focus()
    event.stopPropagation()
  }}>
    {items.map(item => <div key={item.id}>
      <button type="button" aria-expanded={item.children?.length ? open === item.id : undefined} disabled={item.disabled}
        onClick={() => item.children?.length ? setOpen(open === item.id ? '' : item.id) : select(item.id)}>{item.label}</button>
      {open === item.id && item.children && <div className="react-workspace-command-popup">{entries(item.children)}</div>}
    </div>)}
  </nav>
}
