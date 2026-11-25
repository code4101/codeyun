import React, { useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from '@/features/reader/readerThemeOptions'
import type { ReaderContextMenuActions, ReaderContextMenuRequest } from './useReaderContextMenu'
import './readerContextMenu.css'

interface MenuItem {
  id: string
  label: string
  disabled?: boolean
  checked?: boolean
  run?: () => unknown
  children?: MenuItem[]
}

interface Props {
  request: ReaderContextMenuRequest
  actions: ReaderContextMenuActions
  theme: LibraryReaderTheme
  onTheme: (value: LibraryReaderTheme) => void
  onClose: () => void
}

const VIEWPORT_GAP = 4
const enabledButtons = (menu: Element) => Array.from(menu.querySelectorAll<HTMLButtonElement>(':scope > li > button:enabled'))
const fit = (start: number, size: number, viewport: number) => Math.max(VIEWPORT_GAP, Math.min(start, viewport - size - VIEWPORT_GAP))

export function ReaderContextMenu({ request, actions, theme, onTheme, onClose }: Props) {
  const root = useRef<HTMLUListElement>(null)
  const submenu = useRef<HTMLUListElement>(null)
  const [branch, setBranch] = useState<{ id: string; focus: boolean; request: ReaderContextMenuRequest } | null>(null)
  const expanded = branch?.request === request ? branch.id : undefined

  const items: MenuItem[] = []
  if (actions.font) {
    const font = actions.font
    items.push({ id: 'font', label: '字体大小', children: [
      { id: 'larger', label: '放大', disabled: !font.increase, run: () => font.adjust(1) },
      { id: 'smaller', label: '缩小', disabled: !font.decrease, run: () => font.adjust(-1) },
    ] })
  }
  items.push({ id: 'theme', label: '阅读主题', children: LIBRARY_READER_THEME_OPTIONS.map(option => ({
    id: option.value, label: option.label, checked: option.value === theme, run: () => onTheme(option.value),
  })) })
  if (actions.edit) items.push({ id: 'edit', label: '编辑正文', run: actions.edit })
  if (actions.sync) items.push({ id: 'sync', label: '同步原站', run: actions.sync })
  if (actions.crop) items.push({ id: 'crop', label: actions.crop.enabled ? '恢复完整页面' : '裁剪空白边缘', run: actions.crop.toggle })

  useLayoutEffect(() => {
    if (!root.current) return
    const { width, height } = root.current.getBoundingClientRect()
    root.current.style.left = `${fit(request.x, width, window.innerWidth)}px`
    root.current.style.top = `${fit(request.y, height, window.innerHeight)}px`
  }, [request, actions])
  useLayoutEffect(() => { if (root.current) enabledButtons(root.current)[0]?.focus() }, [request])
  useLayoutEffect(() => {
    const menu = submenu.current
    const parent = menu?.parentElement
    if (!menu || !parent) return
    const anchor = parent.getBoundingClientRect()
    const { width, height } = menu.getBoundingClientRect()
    const right = anchor.right - 1
    const left = right + width <= window.innerWidth - VIEWPORT_GAP ? right : anchor.left - width + 1
    menu.style.left = `${fit(left, width, window.innerWidth) - anchor.left}px`
    menu.style.top = `${fit(anchor.top - 5, height, window.innerHeight) - anchor.top}px`
    if (branch?.focus) enabledButtons(menu)[0]?.focus()
  }, [request, actions, branch])
  useEffect(() => {
    function outside(event: Event) {
      if (!(event.target instanceof Node) || !root.current?.contains(event.target)) onClose()
    }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('scroll', outside, true)
    window.addEventListener('resize', onClose)
    window.addEventListener('blur', onClose)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('scroll', outside, true)
      window.removeEventListener('resize', onClose)
      window.removeEventListener('blur', onClose)
    }
  }, [onClose])

  function restoreFocus() { request.origin?.focus({ preventScroll: true }) }

  function keydown(event: KeyboardEvent<HTMLUListElement>) {
    const button = (event.target as Element).closest<HTMLButtonElement>('button')
    const menu = button?.closest('ul')
    if (!button || !menu) return
    const nested = menu === submenu.current
    if (event.key === 'Tab') { onClose(); return }
    if (event.key === 'Escape' || (nested && event.key === 'ArrowLeft')) {
      if (nested) {
        setBranch(null)
        menu.parentElement?.querySelector<HTMLButtonElement>(':scope > button')?.focus()
      } else {
        onClose()
        restoreFocus()
      }
    } else if (event.key === 'ArrowRight' && button.getAttribute('aria-haspopup') === 'menu') {
      button.click()
    } else if (['ArrowUp', 'ArrowDown', 'Home', 'End'].includes(event.key)) {
      const buttons = enabledButtons(menu)
      const step = event.key === 'ArrowUp' ? -1 : 1
      const index = (buttons.indexOf(button) + step + buttons.length) % buttons.length
      if (!nested) setBranch(null)
      if (event.key === 'Home') buttons[0]?.focus()
      else if (event.key === 'End') buttons[buttons.length - 1]?.focus()
      else buttons[index]?.focus()
    } else return
    event.preventDefault()
    event.stopPropagation()
  }

  function render(branchItems: MenuItem[], nested = false) {
    return branchItems.map(item => <li key={item.id} role="none" onPointerEnter={nested ? undefined : () => {
      if (item.id !== expanded) setBranch(item.children ? { id: item.id, focus: false, request } : null)
    }}>
      <button type="button" tabIndex={-1} role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
        aria-checked={item.checked} disabled={item.disabled} aria-haspopup={item.children ? 'menu' : undefined}
        aria-expanded={item.children ? expanded === item.id : undefined}
        onClick={() => {
          if (item.children) setBranch({ id: item.id, focus: true, request })
          else {
            onClose()
            restoreFocus()
            void item.run?.()
          }
        }}>
        {item.label}
        {item.children && <span aria-hidden="true">›</span>}
        {item.checked && <span aria-hidden="true">✓</span>}
      </button>
      {item.children && expanded === item.id &&
        <ul className="reader-context-submenu" ref={submenu} role="menu" aria-label={item.label}>{render(item.children, true)}</ul>}
    </li>)
  }

  return createPortal(<ul className={`reader-context-menu library-reader-theme-dialog is-reader-theme-${theme}`}
    ref={root} role="menu" aria-label="阅读菜单" onContextMenu={event => event.preventDefault()} onKeyDown={keydown}>
    {render(items)}
  </ul>, document.fullscreenElement ?? document.body)
}
