import React, { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { TabRecency } from '@/lib/lingnet/workbench/tabRecency'
import './editorTabs.css'

export interface EditorTab { id: string; title: string; closable?: boolean }

export interface EditorTabsProps {
  tabs: readonly EditorTab[]
  active: string
  visible?: boolean
  label?: string
  evict?: (id: string) => void | Promise<unknown>
  evictionPaused?: boolean
  onActivate: (id: string) => void
  onClose: (id: string) => void
  onMove: (id: string, before: string) => void
  onContextMenu?: (event: MouseEvent, id: string) => void
}

function useTabRecency({ tabs, active, evict, evictionPaused }: EditorTabsProps) {
  const recency = useRef(new TabRecency())
  const mounted = useRef(false)
  const attempt = useRef<{ id: string; model: string; settled: boolean } | undefined>(undefined)
  const [, update] = useState(0)
  useLayoutEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  useLayoutEffect(() => {
    recency.current.sync(tabs, active)
    if (!evict || evictionPaused || attempt.current?.settled === false) return
    const id = recency.current.victim(tabs, active)
    if (!id) { attempt.current = undefined; return }
    const model = JSON.stringify([active, tabs.map(tab => [tab.id, tab.closable])])
    if (attempt.current?.id === id && attempt.current.model === model) return
    const current = { id, model, settled: false }
    attempt.current = current
    // Recheck the committed tab model after the business close resolves. An
    // unsuccessful close stays blocked until the tab model or pause state changes.
    void Promise.resolve().then(() => {
      if (mounted.current) return evict(id)
    }).catch(() => {}).finally(() => {
      current.settled = true
      if (mounted.current) update(revision => revision + 1)
    })
  })
  useLayoutEffect(() => {
    if (evictionPaused && attempt.current?.settled) attempt.current = undefined
  }, [evictionPaused])
  return recency
}

export function EditorTabsView(props: EditorTabsProps) {
  const { tabs, active, visible = true, label = '打开的资源', onActivate, onClose, onMove, onContextMenu } = props
  const root = useRef<HTMLDivElement>(null)
  const dragged = useRef('')
  const recency = useTabRecency(props)

  useLayoutEffect(() => {
    if (!visible) return
    const retainFocus = root.current?.contains(document.activeElement)
    const selected = root.current?.querySelector<HTMLElement>('[aria-selected="true"]')
    selected?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    if (retainFocus) selected?.focus({ preventScroll: true })
  }, [active, visible])

  function activate(id: string) {
    recency.current.touch(id)
    onActivate(id)
  }

  function keydown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const current = tabs[index]
    if (!current) return
    let target = index
    if (event.key === 'ArrowRight') target = (index + 1) % tabs.length
    else if (event.key === 'ArrowLeft') target = (index + tabs.length - 1) % tabs.length
    else if (event.key === 'Home') target = 0
    else if (event.key === 'End') target = tabs.length - 1
    else if (event.key === 'Delete') {
      event.preventDefault()
      if (current.closable !== false) onClose(current.id)
      return
    } else return
    const next = tabs[target]
    if (!next) return
    event.preventDefault()
    event.stopPropagation()
    activate(next.id)
    root.current?.querySelectorAll<HTMLElement>('[role="tab"]')[target]?.focus()
  }

  return <div ref={root} className="editor-tabs" role="tablist" aria-label={label}>
    {tabs.map((tab, index) => {
      const selected = tab.id === active
      const characters = Array.from(tab.title)
      return <div key={tab.id} className={`editor-tab${selected ? ' selected' : ''}`} draggable
        onDragStart={event => {
          dragged.current = tab.id
          event.dataTransfer.effectAllowed = 'move'
          event.dataTransfer.setData('application/x-codeyun-editor-tab', tab.id)
        }}
        onDragEnd={() => { dragged.current = '' }}
        onDragOver={event => { if (dragged.current) event.preventDefault() }}
        onDrop={event => {
          if (!dragged.current) return
          event.preventDefault()
          if (dragged.current !== tab.id) onMove(dragged.current, tab.id)
          dragged.current = ''
        }}
        onAuxClick={event => {
          if (event.button !== 1) return
          event.preventDefault()
          if (tab.closable !== false) onClose(tab.id)
        }}
        onContextMenu={event => onContextMenu?.(event.nativeEvent, tab.id)}>
        <button type="button" role="tab" aria-selected={selected} tabIndex={selected || (!active && index === 0) ? 0 : -1}
          title={tab.title} aria-label={tab.title} onClick={() => activate(tab.id)}
          onKeyDown={event => keydown(event, index)}>{characters.length > 50 ? `${characters.slice(0, 50).join('')}…` : tab.title}</button>
        {tab.closable !== false && <button type="button" className="close-tab" aria-label={`关闭 ${tab.title}`} onClick={() => onClose(tab.id)}>×</button>}
      </div>
    })}
  </div>
}
