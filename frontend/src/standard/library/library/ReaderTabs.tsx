import React, { useLayoutEffect, useRef, type KeyboardEvent } from 'react'
import { TabRecency } from '@lingnet/workbench/tabRecency'
import { readerFileTitle } from './readerFileTitle'
import { readerTabKey } from './readerWorkspaceState'
import type { ReaderContent, ReaderSnapshot } from './mountReaderContent'

export function readerViews(snapshot: ReaderSnapshot) {
  const tabs = snapshot.tabs.map(tab => ({
    id: readerTabKey(tab),
    title: readerFileTitle(tab.title || tab.id, '', tab.kind === 'pdf' ? 'pdf' : ''),
  }))
  if (snapshot.shelfOpen) tabs.unshift({ id: 'view:bookshelf', title: '书架' })
  if (snapshot.settingsOpen) tabs.push({ id: 'view:settings', title: '设置' })
  const active = snapshot.shelfActive ? 'view:bookshelf' : snapshot.settingsActive ? 'view:settings' : snapshot.active
  return { tabs, active }
}

export function useReaderTabLimit(content: ReaderContent, { tabs, active }: ReturnType<typeof readerViews>) {
  const recency = useRef(new TabRecency())
  useLayoutEffect(() => {
    recency.current.sync(tabs, active)
    const victim = recency.current.victim(tabs, active)
    if (victim) void content.workspace.closeTab(victim)
  }, [content, tabs, active])
}

export function ReaderTabs({ tabs, active, visible, content }: ReturnType<typeof readerViews> & { visible: boolean; content: ReaderContent }) {
  const root = useRef<HTMLDivElement>(null)
  const dragged = useRef('')
  const { workspace } = content
  useLayoutEffect(() => {
    if (!visible) return
    const selected = root.current?.querySelector<HTMLElement>('[aria-selected="true"]')
    const retainFocus = root.current?.contains(document.activeElement)
    selected?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
    if (retainFocus) selected?.focus({ preventScroll: true })
  }, [active, visible])

  function keydown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let target = index
    if (event.key === 'ArrowRight') target = (index + 1) % tabs.length
    else if (event.key === 'ArrowLeft') target = (index + tabs.length - 1) % tabs.length
    else if (event.key === 'Home') target = 0
    else if (event.key === 'End') target = tabs.length - 1
    else if (event.key === 'Delete') {
      event.preventDefault()
      void workspace.closeTab(tabs[index]!.id)
      return
    } else return
    event.preventDefault()
    event.stopPropagation()
    void workspace.activateTab(tabs[target]!.id)
    root.current?.querySelectorAll<HTMLElement>('[role="tab"]')[target]?.focus()
  }

  return <div className="editor-tab-strip">
    <div ref={root} className="editor-tabs" role="tablist" aria-label="工作区视图">
      {tabs.map((tab, index) => {
        const selected = tab.id === active
        const characters = Array.from(tab.title)
        return <div key={tab.id} className={`editor-tab${selected ? ' selected' : ''}`} draggable
          onDragStart={event => { dragged.current = tab.id; event.dataTransfer.setData('text/plain', tab.id) }}
          onDragEnd={() => { dragged.current = '' }}
          onDragOver={event => event.preventDefault()}
          onDrop={event => {
            event.preventDefault()
            if (!dragged.current || dragged.current === 'view:bookshelf') return
            const firstBook = workspace.state.tabs[0]
            void workspace.command({ action: 'move', key: dragged.current,
              before: tab.id === 'view:bookshelf' && firstBook ? readerTabKey(firstBook) : tab.id })
          }}
          onAuxClick={event => { if (event.button === 1) { event.preventDefault(); void workspace.closeTab(tab.id) } }}>
          <button type="button" role="tab" aria-selected={selected} tabIndex={selected ? 0 : -1}
            title={tab.title} aria-label={tab.title} onClick={() => { void workspace.activateTab(tab.id) }}
            onKeyDown={event => keydown(event, index)}>{characters.length > 50 ? `${characters.slice(0, 50).join('')}…` : tab.title}</button>
          <button type="button" className="close-tab" aria-label={`关闭 ${tab.title}`} onClick={() => { void workspace.closeTab(tab.id) }}>×</button>
        </div>
      })}
    </div>
  </div>
}
