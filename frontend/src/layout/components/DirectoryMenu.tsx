import React, { useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { getDirectoryNodeEntryPath, isDirectorySubmenu, type AppDirectoryNode } from '@/features/access/directoryTree'
import type { FeatureDirectoryMenuIcon } from '@/features/access/permissionRegistryTypes'
import { NavigationIcon as Icon } from './NavigationIcon'
import './directoryMenu.css'

interface Props {
  label: string
  nodes: AppDirectoryNode[]
  active: string
  routePath: string
  defaultOpenKeys: string[]
  collapsed: boolean
  resolveHref: (path: string) => string
  navigate: (path: string) => void
  onStructureChange: () => void
}

interface Popup {
  key: string
  anchor: HTMLElement
}


export function DirectoryMenu(props: Props) {
  const { nodes, active, routePath, defaultOpenKeys, collapsed, resolveHref, navigate, onStructureChange } = props
  const [openKeys, setOpenKeys] = useState(() => new Set(defaultOpenKeys))
  const [popup, setPopup] = useState<Popup | null>(null)
  const [popupTop, setPopupTop] = useState(8)
  const [popupTail, setPopupTail] = useState(0)
  const panel = useRef<HTMLElement>(null)
  const popupContent = useRef<HTMLDivElement>(null)
  const focusPopup = useRef(false)
  const closeTimer = useRef<number | undefined>(undefined)
  const popupNode = collapsed && popup ? nodes.find(node => node.key === popup.key && !node.disabled) : null

  function cancelClose() {
    window.clearTimeout(closeTimer.current)
  }

  function closeSoon() {
    cancelClose()
    closeTimer.current = window.setTimeout(() => setPopup(null), 180)
  }

  useEffect(() => () => cancelClose(), [])
  useEffect(() => { setPopup(null) }, [routePath, collapsed])
  useEffect(() => {
    setOpenKeys(previous => defaultOpenKeys.every(key => previous.has(key))
      ? previous : new Set([...previous, ...defaultOpenKeys]))
  }, [defaultOpenKeys])
  useLayoutEffect(() => { onStructureChange() }, [nodes, collapsed, openKeys, onStructureChange])

  useLayoutEffect(() => {
    if (!popupNode || !popup || !panel.current || !popupContent.current) return
    const viewport = panel.current
    const content = popupContent.current
    const bounds = popup.anchor.getBoundingClientRect()
    const measure = () => {
      setPopupTop(Math.max(8, Math.min(bounds.top, window.innerHeight - viewport.offsetHeight - 8)))
      setPopupTail(content.offsetHeight > viewport.clientHeight ? Math.floor(viewport.clientHeight * .2) : 0)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    observer.observe(content)
    measure()
    if (focusPopup.current) {
      focusPopup.current = false
      viewport.querySelector<HTMLElement>('a[href], button:not(:disabled)')?.focus()
    }
    return () => observer.disconnect()
  }, [popup, popupNode])

  useEffect(() => {
    if (!popupNode || !popup) return
    const close = () => setPopup(null)
    const pointer = (event: PointerEvent) => {
      const target = event.target as Node
      if (!popup.anchor.contains(target) && !panel.current?.contains(target)) close()
    }
    const key = (event: KeyboardEvent) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return
      if (panel.current?.contains(document.activeElement)) {
        popup.anchor.querySelector<HTMLElement>('[aria-expanded]')?.focus()
      }
      close()
    }
    const scroll = (event: Event) => {
      if (!(event.target instanceof Node) || !panel.current?.contains(event.target)) close()
    }
    window.addEventListener('pointerdown', pointer)
    window.addEventListener('keydown', key)
    window.addEventListener('resize', close)
    window.addEventListener('blur', close)
    window.addEventListener('scroll', scroll, true)
    return () => {
      window.removeEventListener('pointerdown', pointer)
      window.removeEventListener('keydown', key)
      window.removeEventListener('resize', close)
      window.removeEventListener('blur', close)
      window.removeEventListener('scroll', scroll, true)
    }
  }, [popup, popupNode])

  function openPopup(key: string, anchor: HTMLElement, focus = false) {
    cancelClose()
    focusPopup.current = focus
    setPopupTop(anchor.getBoundingClientRect().top)
    setPopup({ key, anchor })
  }

  function activate(path: string, event: MouseEvent<HTMLAnchorElement>) {
    if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    setPopup(null)
    navigate(path)
  }

  function link(path: string, title: string, disabled: boolean, compact: boolean, icon?: FeatureDirectoryMenuIcon, activeKey = path) {
    const content = <><Icon icon={icon} /><span className="directory-label">{title}</span></>
    return disabled
      ? <span className="directory-control" aria-disabled="true">{content}</span>
      : <a className="directory-control" href={resolveHref(path)} aria-label={compact ? title : undefined}
        aria-current={active === activeKey ? 'page' : undefined} onClick={event => activate(path, event)}>{content}</a>
  }

  function item(path: string, title: string, disabled: boolean, compact: boolean, icon?: FeatureDirectoryMenuIcon) {
    return <li key={path}>
      <div className="directory-row" data-directory-row data-active={active === path}
        data-personal-nav-key={`path:${path}`} data-personal-nav-title={title}
        title={compact ? title : undefined}>
        {link(path, title, disabled, compact, icon)}
      </div>
    </li>
  }

  function groupChildren(node: AppDirectoryNode, disabled: boolean) {
    return <ul className="directory-children">
      {node.menuItems.length > 1 && node.menuItems.map(entry => item(entry.path, entry.title, disabled, false))}
      {node.children.map(child => row(child, false, disabled))}
    </ul>
  }

  function row(node: AppDirectoryNode, compact: boolean, parentDisabled = false): React.ReactNode {
    const disabled = parentDisabled || Boolean(node.disabled)
    if (!isDirectorySubmenu(node)) {
      return <React.Fragment key={node.key}>
        {node.menuItems.map(entry => item(entry.path, entry.title, disabled, compact, node.icon))}
        {node.children.map(child => row(child, compact, disabled))}
      </React.Fragment>
    }

    const path = getDirectoryNodeEntryPath(node)
    const open = !disabled && (compact ? popupNode?.key === node.key : openKeys.has(node.key))
    const toggle = (event: MouseEvent<HTMLButtonElement>) => {
      if (compact) {
        if (open) setPopup(null)
        else openPopup(node.key, event.currentTarget.closest<HTMLElement>('[data-directory-row]')!, event.detail === 0)
      } else setOpenKeys(previous => {
        const next = new Set(previous)
        if (open) next.delete(node.key)
        else next.add(node.key)
        return next
      })
    }
    const chevron = <span className="directory-chevron" aria-hidden="true" />
    return <li key={node.key}>
      <div className="directory-row" data-directory-row data-active={active === node.key}
        data-personal-nav-key={`node:${node.key}`} data-personal-nav-title={node.title}
        onPointerEnter={compact && !disabled ? event => {
          if (event.pointerType === 'mouse') openPopup(node.key, event.currentTarget)
        } : undefined}
        onPointerLeave={compact && !disabled ? event => {
          if (event.pointerType === 'mouse') closeSoon()
        } : undefined}>
        {path && link(path, node.title, disabled, compact, node.icon, node.key)}
        <button type="button" className={path ? 'directory-disclosure' : 'directory-control directory-disclosure'}
          aria-expanded={open} aria-label={path || compact ? `${open ? '收起' : '展开'}${node.title}` : undefined}
          onClick={toggle} disabled={disabled}>
          {!path && <><Icon icon={node.icon} /><span className="directory-label">{node.title}</span></>}
          {chevron}
        </button>
      </div>
      {open && !compact && groupChildren(node, disabled)}
    </li>
  }

  const bounds = popup?.anchor.getBoundingClientRect()
  return <nav className="directory-menu" data-collapsed={collapsed} aria-label={props.label}>
    <ul>{nodes.map(node => row(node, collapsed))}</ul>
    {popupNode && bounds && createPortal(
      <nav className="directory-menu directory-popup" ref={panel} aria-label={popupNode.title}
        style={{ top: popupTop, left: bounds.right + 4, maxWidth: Math.max(0, window.innerWidth - bounds.right - 12) }}
        onPointerEnter={cancelClose}
        onPointerLeave={event => { if (event.pointerType === 'mouse') closeSoon() }}>
        <div ref={popupContent}>
          <p className="directory-popup-title">{popupNode.title}</p>
          {groupChildren(popupNode, false)}
        </div>
        {popupTail > 0 && <div aria-hidden="true" style={{ height: popupTail }} />}
      </nav>,
      document.body,
    )}
  </nav>
}
