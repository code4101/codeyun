import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import type { WorkspaceMenuItem } from './workspaceMenu'
import './workspaceMenu.css'

type MenuPath = string[]

function hasPrefix(path: MenuPath, prefix: MenuPath) {
  return path.length >= prefix.length && prefix.every((id, index) => path[index] === id)
}

function MenuPopup({ nested, children, tooltip }: { nested: boolean; children: ReactNode; tooltip?: boolean }) {
  const panel = useRef<HTMLDivElement>(null)

  useLayoutEffect(() => {
    const element = panel.current
    const anchor = element?.previousElementSibling
    if (!element || !anchor) return

    function position() {
      if (!element || !anchor) return
      const bounds = anchor.getBoundingClientRect()
      const { width, height } = element.getBoundingClientRect()
      const preferred = nested ? bounds.right : bounds.left
      const alternate = (nested ? bounds.left : bounds.right) - width
      const left = preferred + width > window.innerWidth - 4 ? alternate : preferred
      const top = nested ? bounds.top : bounds.bottom
      element.style.left = `${Math.max(4, Math.min(left, window.innerWidth - width - 4))}px`
      element.style.top = `${Math.max(4, Math.min(top, window.innerHeight - height - 4))}px`
    }

    position()
    window.addEventListener('resize', position)
    document.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      document.removeEventListener('scroll', position, true)
    }
  })

  return <div ref={panel} role={tooltip ? 'tooltip' : 'menu'} className="workspace-menu-popup">{children}</div>
}

export interface WorkspaceMenuProps {
  items: WorkspaceMenuItem[]
  disabled?: boolean
  hidden?: boolean
  onSelect: (id: string) => void
  onRefresh?: () => void
}

export function WorkspaceMenuView({ items, disabled, hidden, onSelect, onRefresh }: WorkspaceMenuProps) {
  const [open, setOpen] = useState<MenuPath>([])
  const [reason, setReason] = useState('')
  const pinned = useRef<MenuPath>([])
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const root = useRef<HTMLElement>(null)
  const close = useCallback(() => {
    clearTimeout(timer.current)
    pinned.current = []
    setOpen([])
    setReason('')
  }, [])

  useEffect(() => {
    function outside(event: PointerEvent) {
      if (!root.current?.contains(event.target as Node)) close()
    }
    function escape(event: globalThis.KeyboardEvent) {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      const active = root.current?.querySelector<HTMLButtonElement>('[aria-expanded="true"]')
      if (!active) return
      if (root.current?.contains(document.activeElement)) active.focus()
      close()
    }
    window.addEventListener('blur', close)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      clearTimeout(timer.current)
      window.removeEventListener('blur', close)
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [close])
  useEffect(() => { if (disabled || hidden) close() }, [disabled, hidden, close])

  function openBranch(branch: MenuPath) {
    clearTimeout(timer.current)
    pinned.current = branch
    setOpen(branch)
  }

  function navigate(event: KeyboardEvent<HTMLButtonElement>, path: MenuPath, branch: MenuPath, expandable: boolean) {
    const button = event.currentTarget
    const menu = button.parentElement?.parentElement
    if (!menu) return
    const { key } = event
    const nested = path.length > 0
    if (expandable && button.getAttribute('aria-disabled') !== 'true' && key === (nested ? 'ArrowRight' : 'ArrowDown')) {
      event.preventDefault()
      openBranch(branch)
      requestAnimationFrame(() => button.nextElementSibling?.querySelector<HTMLButtonElement>('[role="menuitem"]')?.focus())
      return
    }
    if (nested && key === 'ArrowLeft') {
      event.preventDefault()
      openBranch(path.slice(0, -1))
      if (menu.previousElementSibling instanceof HTMLElement) menu.previousElementSibling.focus()
      return
    }
    const offset = key === (nested ? 'ArrowDown' : 'ArrowRight') ? 1 : key === (nested ? 'ArrowUp' : 'ArrowLeft') ? -1 : 0
    if (!offset && key !== 'Home' && key !== 'End') return
    const siblings = [...menu.querySelectorAll<HTMLButtonElement>(':scope > .workspace-menu-item > button')]
    const index = key === 'Home' ? 0 : key === 'End' ? siblings.length - 1 : (siblings.indexOf(button) + offset + siblings.length) % siblings.length
    event.preventDefault()
    siblings[index]?.focus()
  }

  function renderItem(item: WorkspaceMenuItem, path: MenuPath) {
    if (item.separator) return <hr key={item.id} role="separator" />
    const branch = [...path, item.id]
    const children = item.children
    const expandable = Boolean(children?.length)
    const expanded = expandable && hasPrefix(open, branch)
    const unavailable = disabled || item.disabled
    const reasonKey = JSON.stringify(branch)
    return <div key={item.id} className="workspace-menu-item" role="none" data-menu={expandable ? item.id : undefined}
      onPointerEnter={event => {
        if (event.pointerType !== 'mouse') return
        const target = expandable && !unavailable ? branch : path
        if (!hasPrefix(target, pinned.current) && !hasPrefix(pinned.current, target)) return
        clearTimeout(timer.current)
        if (expandable && !unavailable) onRefresh?.()
        setOpen(target.length < pinned.current.length ? pinned.current : target)
      }}
      onPointerLeave={() => {
        if (!expandable || hasPrefix(pinned.current, branch)) return
        clearTimeout(timer.current)
        timer.current = setTimeout(() => setOpen(active => hasPrefix(active, branch) ? path : active), 200)
      }}>
      <button type="button" role="menuitem" aria-expanded={expandable ? expanded : undefined}
        aria-haspopup={expandable ? 'menu' : undefined} aria-disabled={unavailable || undefined}
        aria-description={item.disabledReason} data-command={expandable ? undefined : item.id}
        onKeyDown={event => navigate(event, path, branch, expandable)}
        onFocus={event => {
          onRefresh?.()
          if (item.disabledReason && event.currentTarget.matches(':focus-visible')) setReason(reasonKey)
        }}
        onBlur={() => setReason('')}
        onClick={() => {
          if (unavailable) return
          if (!expandable) { close(); onSelect(item.id); return }
          if (branch.length === pinned.current.length && hasPrefix(pinned.current, branch)) close()
          else { onRefresh?.(); openBranch(branch) }
        }}>
        {item.label}
        {expandable && path.length > 0 && <span aria-hidden="true">›</span>}
        {item.disabledReason && <span className="workspace-menu-reason" role="img" aria-label={item.disabledReason}
          onPointerEnter={() => setReason(reasonKey)} onPointerLeave={() => setReason('')}>!</span>}
      </button>
      {expanded && !unavailable
        ? <MenuPopup nested={path.length > 0}>{children?.map(child => renderItem(child, branch))}</MenuPopup>
        : item.disabledReason && reason === reasonKey && <MenuPopup nested tooltip>{item.disabledReason}</MenuPopup>}
    </div>
  }

  return <header ref={root} className="workspace-menu" hidden={hidden}>
    <div className="workspace-menubar" role="menubar" aria-label="工作区菜单">
      {items.map(item => renderItem(item, []))}
    </div>
  </header>
}
