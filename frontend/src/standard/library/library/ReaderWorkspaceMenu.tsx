import React, { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { LIBRARY_READER_THEME_OPTIONS } from '@/features/reader/readerThemeOptions'
import { withUiLevel } from '@/router/uiPresentation'
import { readerLocation } from './bookReaderRoute'
import { readerTabKey } from './readerWorkspaceState'
import type { ReaderContent, ReaderSnapshot } from './mountReaderContent'

type MenuPath = string[]

export function ReaderWorkspaceMenu({ content, snapshot, hidden }: { content: ReaderContent; snapshot: ReaderSnapshot; hidden: boolean }) {
  const root = useRef<HTMLElement>(null)
  const [open, setOpen] = useState<MenuPath>([])
  const pinned = useRef<MenuPath>([])
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  function close() {
    clearTimeout(timer.current)
    pinned.current = []
    setOpen([])
  }

  useEffect(() => {
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) close()
    }
    window.addEventListener('blur', close)
    document.addEventListener('pointerdown', outside)
    return () => {
      clearTimeout(timer.current)
      window.removeEventListener('blur', close)
      document.removeEventListener('pointerdown', outside)
    }
  }, [])
  useEffect(() => { if (hidden) close() }, [hidden])

  const current = snapshot.tabs.find(tab => readerTabKey(tab) === snapshot.active)
  const pageHref = content.resolve(snapshot.shelfActive
    ? { name: 'ReaderWorkspace', query: { view: 'bookshelf' } }
    : readerLocation(current))
  const items: WorkspaceMenuItem[] = [
    { id: 'file', label: '文件', children: [{ id: 'shelf', label: '打开书架' }] },
    { id: 'settings', label: '设置', children: [
      { id: 'open-settings', label: '打开设置' },
      { id: 'theme', label: '阅读主题', children: LIBRARY_READER_THEME_OPTIONS.map(theme => ({
        id: `theme:${theme.value}`, label: `${theme.value === snapshot.theme ? '✓ ' : ''}${theme.label}`,
      })) },
    ] },
    { id: 'window', label: '窗口', children: [
      { id: 'immersive', label: '沉浸式全屏', disabled: snapshot.shelfActive || snapshot.settingsActive || !snapshot.active },
      ...snapshot.windowItems,
      { id: 'open-standalone', label: '单独打开本页' },
    ] },
  ]

  function select(id: string) {
    close()
    if (id === 'immersive') { void content.immersion.enter(); return }
    if (content.windowCommand(id)) return
    if (id === 'shelf') content.workspace.openShelf()
    else if (id === 'open-settings') content.workspace.openSettings()
    else if (id === 'open-standalone') window.open(withUiLevel(pageHref, 1), '_blank', 'noopener,noreferrer')
    else {
      const theme = LIBRARY_READER_THEME_OPTIONS.find(option => id === `theme:${option.value}`)
      if (theme) content.setTheme(theme.value)
    }
  }

  function enter(path: MenuPath) {
    clearTimeout(timer.current)
    if (pinned.current.some((id, index) => index < path.length && id !== path[index])) return
    setOpen(path)
  }
  function leave(path: MenuPath) {
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setOpen(pinned.current.length ? pinned.current : path.slice(0, -1)), 200)
  }
  function toggle(path: MenuPath) {
    if (pinned.current[pinned.current.length - 1] === path[path.length - 1]) { close(); return }
    clearTimeout(timer.current)
    pinned.current = path
    setOpen(path)
  }
  function keydown(event: KeyboardEvent<HTMLElement>) {
    const button = (event.target as Element).closest<HTMLButtonElement>('button[role="menuitem"]')
    const item = button?.parentElement
    const menu = item?.parentElement
    if (!button || !item || !menu) return
    if (event.key === 'Escape') {
      event.preventDefault()
      close()
      root.current?.querySelector<HTMLButtonElement>(`[data-menu="${open[0]}"] > button`)?.focus()
      return
    }
    const horizontal = menu.getAttribute('role') === 'menubar'
    const nextKey = horizontal ? 'ArrowRight' : 'ArrowDown'
    const previousKey = horizontal ? 'ArrowLeft' : 'ArrowUp'
    if (event.key === nextKey || event.key === previousKey) {
      const siblings = Array.from(menu.querySelectorAll<HTMLButtonElement>(':scope > li > button:not(:disabled)'))
      const index = siblings.indexOf(button)
      siblings[(index + (event.key === nextKey ? 1 : siblings.length - 1)) % siblings.length]?.focus()
      event.preventDefault()
    } else if (event.key === (horizontal ? 'ArrowDown' : 'ArrowRight') && button.hasAttribute('aria-expanded')) {
      event.preventDefault()
      if (button.getAttribute('aria-expanded') === 'false') button.click()
      requestAnimationFrame(() => item.querySelector<HTMLButtonElement>(':scope > ul > li > button:not(:disabled)')?.focus())
    } else if (!horizontal && event.key === 'ArrowLeft') {
      event.preventDefault()
      const parent = menu.parentElement?.querySelector<HTMLButtonElement>(':scope > button')
      if (parent) { parent.click(); parent.focus() }
    }
  }

  function render(branch: WorkspaceMenuItem[], path: MenuPath = []) {
    return <ul role={path.length ? 'menu' : 'menubar'} aria-label={path.length ? undefined : '工作区菜单'}>
      {branch.map(item => {
        const next = [...path, item.id]
        const expanded = open[next.length - 1] === item.id && path.every((id, index) => open[index] === id)
        return <li key={item.id} role="none" data-menu={item.children ? item.id : undefined}
          onPointerEnter={item.children ? () => enter(next) : () => enter(path)}
          onPointerLeave={item.children ? () => leave(next) : undefined}>
          <button type="button" role="menuitem" disabled={item.disabled} data-command={item.children ? undefined : item.id}
            aria-haspopup={item.children ? 'menu' : undefined} aria-expanded={item.children ? expanded : undefined}
            onClick={() => item.children ? toggle(next) : select(item.id)}>
            {item.label}{item.children && path.length > 0 && <span aria-hidden="true">›</span>}
          </button>
          {item.children && expanded && render(item.children, next)}
        </li>
      })}
    </ul>
  }
  return <header ref={root} className="workspace-menu" hidden={hidden} onKeyDown={keydown}>{render(items)}</header>
}
