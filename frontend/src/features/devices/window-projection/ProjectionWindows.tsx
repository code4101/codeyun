import React, { useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { TabRecency } from '@/lib/lingnet/workbench/tabRecency'
import { NavigationIcon } from '@/layout/components/NavigationIcon'
import type { ProjectionControl } from './WindowProjectionWorkspace'
import type { NativeWindow, ProjectionView } from './windowProjectionController'

function applicationIcon({ application, read_only }: NativeWindow) {
  const app = application.toLowerCase()
  if (read_only || /mumu|nemu/.test(app)) return 'game'
  if (/chrome|msedge|firefox|browser/.test(app)) return 'research'
  if (/explorer/.test(app)) return 'tools'
  if (/codex|chatgpt/.test(app)) return 'ai'
  if (/code\.exe|terminal|powershell|cmd\.exe|python/.test(app)) return 'admin'
  if (/word|excel|notepad|wps|acrobat/.test(app)) return 'notes'
  return 'cluster'
}

export function WindowList({ view, controller }: { view: ProjectionView; controller: ProjectionControl }) {
  const [search, setSearch] = useState('')
  const visible = view.windows.filter(item => `${item.application} ${item.title}`.toLowerCase().includes(search.toLowerCase()))
  return <>
    <div className="window-search">
      <input value={search} onChange={event => setSearch(event.target.value)} placeholder="搜索应用或窗口…" aria-label="搜索本机窗口" />
      <button type="button" disabled={view.listing} title="刷新窗口清单" aria-label="刷新窗口清单" onClick={() => void controller.current?.loadWindows()}>↻</button>
    </div>
    <div className="window-list">
      {visible.map(item => <button type="button" key={item.id} title={`${item.title} · ${item.application}`}
        aria-pressed={item.id === view.selected} onClick={() => void controller.current?.selectWindow(item.id)}>
        {item.icon && !view.failedIcons.has(item.id)
          ? <img src={item.icon} className="window-icon" alt="" onError={() => controller.current?.iconFailed(item.id)} />
          : <span className="window-icon"><NavigationIcon icon={applicationIcon(item)} /></span>}
        <span className="window-title">{item.title}</span>
      </button>)}
      {!visible.length && <p>{view.listing ? '正在读取窗口…' : '暂无匹配的可见窗口'}</p>}
    </div>
  </>
}

export function ProjectionTabs({ tabs, active, controller }: { tabs: NativeWindow[]; active: string; controller: ProjectionControl }) {
  const dragged = useRef('')
  const root = useRef<HTMLDivElement>(null)
  const recency = useRef(new TabRecency())

  useLayoutEffect(() => {
    recency.current.sync(tabs, active)
    const victim = recency.current.victim(tabs, active)
    if (victim) void controller.current?.closeWindowTab(victim)
  }, [tabs, active, controller])

  useLayoutEffect(() => {
    const selected = root.current?.querySelector<HTMLElement>('[aria-selected="true"]')
    selected?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
    if (root.current?.contains(document.activeElement)) selected?.focus({ preventScroll: true })
  }, [active])

  function keydown(event: KeyboardEvent<HTMLButtonElement>, index: number, id: string) {
    let target: number
    if (event.key === 'ArrowRight') target = (index + 1) % tabs.length
    else if (event.key === 'ArrowLeft') target = (index + tabs.length - 1) % tabs.length
    else if (event.key === 'Home') target = 0
    else if (event.key === 'End') target = tabs.length - 1
    else if (event.key === 'Delete') {
      event.preventDefault()
      void controller.current?.closeWindowTab(id)
      return
    } else return
    event.preventDefault()
    void controller.current?.selectWindow(tabs[target]!.id)
    root.current?.querySelectorAll<HTMLElement>('[role="tab"]')[target]?.focus()
  }

  if (!tabs.length) return null
  return <div className="editor-tabs" ref={root} role="tablist" aria-label="打开的应用窗口">
    {tabs.map(({ id, title }, index) => {
      const selected = active === id
      const chars = Array.from(title)
      return <div key={id} className={selected ? 'editor-tab selected' : 'editor-tab'} draggable
        onDragStart={event => { dragged.current = id; event.dataTransfer.setData('text/plain', id); event.dataTransfer.effectAllowed = 'move' }}
        onDragEnd={() => { dragged.current = '' }} onDragOver={event => { if (dragged.current) event.preventDefault() }}
        onDrop={event => {
          if (!dragged.current) return
          event.preventDefault()
          controller.current?.moveWindowTab(dragged.current, id)
        }} onAuxClick={event => {
          if (event.button !== 1) return
          event.preventDefault()
          void controller.current?.closeWindowTab(id)
        }}>
        <button type="button" role="tab" aria-selected={selected} tabIndex={selected ? 0 : -1} title={title} aria-label={title}
          onClick={() => void controller.current?.selectWindow(id)} onKeyDown={event => keydown(event, index, id)}>
          {chars.length > 50 ? `${chars.slice(0, 50).join('')}…` : title}
        </button>
        <button type="button" className="close-tab" aria-label={`关闭 ${title}`} onClick={() => void controller.current?.closeWindowTab(id)}>×</button>
      </div>
    })}
  </div>
}
