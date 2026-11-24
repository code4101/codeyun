import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, type ComponentProps } from 'react'
import { createPortal } from 'react-dom'
import { getDirectoryOpenKeys, type AppDirectoryNode } from '@/features/access/directoryTree'
import { DirectoryMenu } from './DirectoryMenu'
import { NavigationIcon } from './NavigationIcon'
import { SidebarAccount } from './SidebarAccount'
import { useSidebarSizing } from './useSidebarSizing'
import './appSidebar.css'

interface DirectoryItem { key: string; title: string }

interface Props extends Pick<ComponentProps<typeof SidebarAccount>, 'user' | 'action' | 'isAuthenticated' | 'visible' | 'routeId'> {
  mainNodes: AppDirectoryNode[]
  footerNodes: AppDirectoryNode[]
  active: string
  matchedPath: string
  routePath: string
  navigationStatus: string | null
  preferencesReady: boolean
  accountPath: string
  preparePreferences: () => void
  hideItem: (item: DirectoryItem) => void
  hideSidebar: () => void
  resolveHref: (path: string) => string
  navigate: (path: string) => void
}

export function AppSidebar(props: Props) {
  const sizing = useSidebarSizing()
  const { visible, routeId, isAuthenticated, accountPath, preparePreferences } = props
  const [overflows, setOverflows] = useState(false)
  const [context, setContext] = useState<{ x: number; y: number; item?: DirectoryItem } | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const rows = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const mainOpen = useMemo(() => getDirectoryOpenKeys(props.mainNodes, props.matchedPath), [props.mainNodes, props.matchedPath])
  const footerOpen = useMemo(() => getDirectoryOpenKeys(props.footerNodes, props.matchedPath), [props.footerNodes, props.matchedPath])

  useLayoutEffect(() => {
    const viewport = scroll.current
    const content = rows.current
    if (!viewport || !content || !visible) return
    const measure = () => setOverflows(content.offsetHeight > viewport.clientHeight)
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    observer.observe(content)
    measure()
    return () => observer.disconnect()
  }, [visible])
  useLayoutEffect(() => { sizing.measure() }, [sizing.measure, visible, props.footerNodes, props.mainNodes])

  useEffect(() => { setContext(null) }, [routeId, visible])
  useLayoutEffect(() => {
    const popup = menu.current
    if (!popup || !context) return
    popup.style.left = `${Math.max(4, Math.min(context.x, innerWidth - popup.offsetWidth - 4))}px`
    popup.style.top = `${Math.max(4, Math.min(context.y, innerHeight - popup.offsetHeight - 4))}px`
    popup.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  }, [context])

  useEffect(() => {
    if (!visible || !sizing.aside) return
    const close = () => setContext(null)
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) close()
    }
    const open = (event: MouseEvent) => {
      const target = event.target
      if (event.defaultPrevented || !(target instanceof Element)) return
      close()
      const row = target.closest<HTMLElement>('[data-directory-row]')
      const key = row?.dataset.personalNavKey
      const title = row?.dataset.personalNavTitle
      const item = key && title && isAuthenticated && key !== `path:${accountPath}` ? { key, title } : undefined
      const background = target === scroll.current || target === rows.current || target === sizing.aside
      if (row ? !item : !background) return
      if (item) preparePreferences()
      event.preventDefault()
      setContext({ x: event.clientX, y: event.clientY, item })
    }
    window.addEventListener('contextmenu', open)
    window.addEventListener('pointerdown', outside)
    window.addEventListener('resize', close)
    window.addEventListener('blur', close)
    window.addEventListener('scroll', close, true)
    return () => {
      window.removeEventListener('contextmenu', open)
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('resize', close)
      window.removeEventListener('blur', close)
      window.removeEventListener('scroll', close, true)
    }
  }, [visible, sizing.aside, isAuthenticated, accountPath, preparePreferences])

  const directory = {
    active: props.active,
    routePath: props.routePath,
    collapsed: visible && sizing.collapsed,
    resolveHref: props.resolveHref,
    navigate: props.navigate,
    onStructureChange: sizing.measure,
  }

  function chooseContextEntry() {
    if (context?.item) props.hideItem(context.item)
    else props.hideSidebar()
    setContext(null)
  }

  return <aside ref={sizing.setAside} hidden={!visible}
    className={`main-aside${sizing.resizing ? ' is-resizing' : ''}`} style={{ width: sizing.width }}>
    <div className={`aside-toolbar${sizing.collapsed ? ' collapsed' : ''}`}>
      <button className="toggle-button" type="button" aria-label={sizing.collapsed ? '展开侧栏' : '收起侧栏'}
        aria-expanded={!sizing.collapsed} onClick={sizing.toggle}>
        <NavigationIcon icon={sizing.collapsed ? 'expand' : 'fold'} />
      </button>
    </div>
    {props.navigationStatus && <div className="navigation-loading" role="status">{props.navigationStatus}</div>}
    <div ref={scroll} className={`main-menu-scroll${overflows ? ' has-overflow' : ''}`}>
      <div ref={rows} className="main-menu">
        <DirectoryMenu {...directory} label="主导航" nodes={props.mainNodes} defaultOpenKeys={mainOpen} />
      </div>
    </div>
    {props.footerNodes.length > 0 && <div className="aside-bottom-menu">
      <DirectoryMenu {...directory} label="辅助导航" nodes={props.footerNodes} defaultOpenKeys={footerOpen} />
    </div>}
    <SidebarAccount user={props.user} isAuthenticated={isAuthenticated} collapsed={sizing.collapsed}
      visible={visible} routeId={routeId} action={props.action} />
    {!sizing.collapsed && <div className="aside-resize-handle" title="拖拽调整侧边栏宽度，双击恢复自动宽度"
      onPointerDown={sizing.startResize} onPointerMove={sizing.resize}
      onLostPointerCapture={sizing.stopResize} onDoubleClick={sizing.resetWidth} />}
    {visible && context && createPortal(
      <div ref={menu} className="navigation-context-menu" role="menu" aria-label="导航栏菜单"
        onContextMenu={event => event.preventDefault()}
        onKeyDown={event => {
          if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation() }
          if (event.key === 'Escape' || event.key === 'Tab') setContext(null)
        }}>
        <button type="button" role="menuitem" disabled={Boolean(context.item && !props.preferencesReady)}
          onClick={chooseContextEntry}>{context.item ? `隐藏「${context.item.title}」` : '隐藏整个导航栏'}</button>
      </div>, document.body)}
  </aside>
}
