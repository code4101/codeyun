import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ComponentProps } from 'react'
import { createPortal } from 'react-dom'
import { buildVisibleAppDirectory, filterPersonalNavigation } from '@/features/access/appDirectory'
import { startAccessContextRecovery } from '@/features/access/accessContextRecovery'
import { getDirectoryActiveKey, getDirectoryOpenKeys } from '@/features/access/directoryTree'
import { readFeatureAccess, type FeatureAccessSession } from '@/features/access/featureAccessSession'
import { accountMenuPath, type NavigationPreferences } from '@/features/account/navigationPreferences'
import type { AccountSession } from '@/features/account/accountSession'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import '@/directives/contextMenu.css'
import { DirectoryMenu } from './DirectoryMenu'
import { NavigationIcon } from './NavigationIcon'
import { SidebarAccount } from './SidebarAccount'
import { useSidebarSizing } from './useSidebarSizing'
import './appSidebar.css'

interface DirectoryItem { key: string; title: string }

interface Props extends Pick<ComponentProps<typeof SidebarAccount>, 'action' | 'visible' | 'routeId'> {
  account: AccountSession
  permissions: FeatureAccessSession
  matchedPath: string
  routePath: string
  preferences: NavigationPreferences
  hideSidebar: () => void
  resolveHref: (path: string) => string
  navigate: (path: string) => void
}

export function AppSidebar(props: Props) {
  const sizing = useSidebarSizing()
  const { visible, routeId, account, permissions, matchedPath, preferences } = props
  const { user, token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const isAuthenticated = Boolean(token)
  const isAdmin = Boolean(user?.is_superuser)
  const permissionState = useSyncExternalStore(permissions.subscribe, permissions.getSnapshot)
  const preferenceState = useSyncExternalStore(preferences.subscribe, preferences.getSnapshot)
  const { mainNodes, footerNodes, nodes } = useMemo(() => {
    const { flatItems, isAllowed } = readFeatureAccess(permissionState)
    const authorizedNodes = buildVisibleAppDirectory({ layout: flatItems, isAllowed, isAuthenticated, isAdmin })
    const nodes = filterPersonalNavigation(authorizedNodes, preferenceState.hidden)
    return { nodes, mainNodes: nodes.filter(node => node.slot === 'main'), footerNodes: nodes.filter(node => node.slot === 'footer') }
  }, [permissionState, isAuthenticated, isAdmin, preferenceState.hidden])
  const navigationStatus = permissionState.context ? null
    : permissionState.error ? '导航加载失败，正在自动重试…' : '正在加载导航…'
  const needsRecovery = !permissionState.context || Boolean(permissionState.error)
  const [overflows, setOverflows] = useState(false)
  const [context, setContext] = useState<{ x: number; y: number; item?: DirectoryItem } | null>(null)
  const scroll = useRef<HTMLDivElement>(null)
  const rows = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const mainOpen = useMemo(() => getDirectoryOpenKeys(mainNodes, matchedPath), [mainNodes, matchedPath])
  const footerOpen = useMemo(() => getDirectoryOpenKeys(footerNodes, matchedPath), [footerNodes, matchedPath])

  useEffect(() => {
    if (!needsRecovery) return
    return startAccessContextRecovery({
      needsRecovery: () => {
        const current = permissions.getSnapshot()
        return !current.context || Boolean(current.error)
      },
      reload: () => permissions.loadContext(true),
    })
  }, [permissions, needsRecovery])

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
  useLayoutEffect(() => { sizing.measure() }, [sizing.measure, visible, footerNodes, mainNodes])

  useEffect(() => { setContext(null) }, [routeId, visible, user?.id])
  useLayoutEffect(() => {
    const popup = menu.current
    if (!popup || !context) return
    popup.style.left = `${Math.max(4, Math.min(context.x, innerWidth - popup.offsetWidth - 4))}px`
    popup.style.top = `${Math.max(4, Math.min(context.y, innerHeight - popup.offsetHeight - 4))}px`
    popup.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  }, [context])

  useEffect(() => {
    if (!visible || !sizing.aside) return
    return registerContextMenuSurface(sizing.aside)
  }, [visible, sizing.aside])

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
      const item = key && title && isAuthenticated && key !== `path:${accountMenuPath}` ? { key, title } : undefined
      const background = target === scroll.current || target === rows.current || target === sizing.aside
      if (row ? !item : !background) return
      if (item) {
        const current = preferences.getSnapshot()
        if (current.error && !current.loaded) void preferences.request()
      }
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
  }, [visible, sizing.aside, isAuthenticated, preferences])

  const directory = {
    active: getDirectoryActiveKey(nodes, matchedPath),
    routePath: props.routePath,
    collapsed: visible && sizing.collapsed,
    resolveHref: props.resolveHref,
    navigate: props.navigate,
    onStructureChange: sizing.measure,
  }

  function chooseContextEntry() {
    if (context?.item) {
      const current = preferences.getSnapshot()
      if (current.loaded && !current.busy) void preferences.request({ ...context.item, hidden: true })
    } else props.hideSidebar()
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
    {navigationStatus && <div className="navigation-loading" role="status">{navigationStatus}</div>}
    {preferenceState.error && <div className="navigation-loading navigation-error" role="alert">{preferenceState.error}</div>}
    <div ref={scroll} className={`main-menu-scroll${overflows ? ' has-overflow' : ''}`}>
      <div ref={rows} className="main-menu">
        <DirectoryMenu {...directory} label="主导航" nodes={mainNodes} defaultOpenKeys={mainOpen} />
      </div>
    </div>
    {footerNodes.length > 0 && <div className="aside-bottom-menu">
      <DirectoryMenu {...directory} label="辅助导航" nodes={footerNodes} defaultOpenKeys={footerOpen} />
    </div>}
    <SidebarAccount user={user} isAuthenticated={isAuthenticated} collapsed={sizing.collapsed}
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
        <button type="button" role="menuitem" disabled={Boolean(context.item && (!preferenceState.loaded || preferenceState.busy))}
          onClick={chooseContextEntry}>{context.item ? `隐藏「${context.item.title}」` : '隐藏整个导航栏'}</button>
      </div>, document.body)}
  </aside>
}
