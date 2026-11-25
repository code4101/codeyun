import React, { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import './workspaceTabs.css'

interface Tab { id: string; label: string; closable?: boolean }
interface Props {
  tabs: Tab[]
  active: string
  label: string
  activate: (id: string) => void
  close: (id: string) => void
  move: (id: string, before: string) => void
}

export function WorkspaceTabs({ tabs, active, label, activate, close, move }: Props) {
  const root = useRef<HTMLDivElement>(null)
  const dragging = useRef('')
  useLayoutEffect(() => {
    const selected = root.current?.querySelector<HTMLElement>('[aria-selected=true]')
    selected?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    if (root.current?.contains(document.activeElement)) selected?.focus({ preventScroll: true })
  }, [active])

  function keydown(event: KeyboardEvent<HTMLButtonElement>, tab: Tab, index: number) {
    const target = ({
      ArrowLeft: (index + tabs.length - 1) % tabs.length,
      ArrowRight: (index + 1) % tabs.length, Home: 0, End: tabs.length - 1,
    } as Record<string, number>)[event.key]
    if (target !== undefined) {
      event.preventDefault()
      activate(tabs[target]!.id)
    } else if (event.key === 'Delete' && tab.closable !== false) {
      event.preventDefault()
      close(tab.id)
    }
  }

  return <div ref={root} className="react-workspace-tabs" role="tablist" aria-label={label}>
    {tabs.map((tab, index) => {
      const selected = tab.id === active
      const characters = Array.from(tab.label)
      return <div key={tab.id} className="react-workspace-tab" data-active={selected} draggable
        onDragStart={event => { dragging.current = tab.id; event.dataTransfer.setData('text/x-codeyun-view', tab.id) }}
        onDragEnd={() => { dragging.current = '' }}
        onDragOver={event => { if (dragging.current) event.preventDefault() }}
        onDrop={event => {
          if (!dragging.current) return
          event.preventDefault()
          move(dragging.current, tab.id)
          dragging.current = ''
        }}
        onAuxClick={event => { if (event.button === 1 && tab.closable !== false) { event.preventDefault(); close(tab.id) } }}>
        <button type="button" role="tab" aria-selected={selected} tabIndex={selected ? 0 : -1}
          aria-label={tab.label} title={tab.label} onClick={() => activate(tab.id)}
          onKeyDown={event => keydown(event, tab, index)}>{characters.length > 50 ? `${characters.slice(0, 50).join('')}…` : tab.label}</button>
        {tab.closable !== false && <button type="button" className="react-workspace-tab-close" aria-label={`关闭 ${tab.label}`}
          onClick={() => close(tab.id)}>×</button>}
      </div>
    })}
  </div>
}
