import React, { useCallback, useEffect, useId, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import { createPortal } from 'react-dom'
import { BOTTOM_DOCK_RAIL_SIZE, dockGeometry, dockPanelLimit } from './dockGeometry'
import { dockSideLabels, dockSides, maximumDockSize, minimumDockSizes, type DockLayout, type DockSide, type DockTool } from './dockLayout'
import { ToolMoveMenu } from './ToolMoveMenu'
import { registerContextMenuSurface } from '@/lib/lingnet/workbench/contextMenu'
import type { DockToolRequest } from '@/lib/lingnet/workbench/dockStore'
import bilibiliLogo from '@/lib/lingnet/workbench/bilibili-official.png'
import styles from './workbenchDock.module.css'

export type WorkbenchDockActions = {
  toggle(id: string, additive: boolean): void
  move(id: string, side: DockSide, before?: string): void
  resize(side: DockSide, size: number, maximum: number): void
  split(side: DockSide, first: string, second: string, ratio: number): void
}

export type { DockToolRequest } from '@/lib/lingnet/workbench/dockStore'
export interface WorkbenchDockHandle { closeMobileTool(): void }
type ToolMenu = { id: string; x: number; y: number; trigger: HTMLButtonElement }
type ToolPair = [first: string, second: string]
const dragType = 'text/x-codeyun-dock'

export function WorkbenchDock({ layout, tools, actions, request, header, children, renderTool, renderTitle, renderActions,
  contentOnly = false, contentScroll = 'hidden', nestedMoveMenu = false, controls, onVisibleTools, onMobileToolSelected,
  onContextMenu, onResized }: {
  layout: DockLayout
  tools: readonly DockTool[]
  actions: WorkbenchDockActions
  request: DockToolRequest | null
  header?: ReactNode
  children?: ReactNode
  renderTool(id: string, active: boolean): ReactNode
  renderTitle(id: string): ReactNode
  renderActions(id: string): ReactNode
  contentOnly?: boolean
  contentScroll?: 'auto' | 'hidden'
  nestedMoveMenu?: boolean
  controls?: Ref<WorkbenchDockHandle>
  onVisibleTools?: (tools: readonly string[]) => void
  onMobileToolSelected?: (id: string) => void
  onContextMenu?: (event: MouseEvent) => void
  onResized?: () => void
}) {
  const root = useRef<HTMLDivElement>(null)
  const destinations = useRef<Partial<Record<DockSide | 'mobile', HTMLDivElement | null>>>({})
  const stopResize = useRef<(() => void) | undefined>(undefined)
  const mobilePanel = useRef<HTMLElement>(null)
  const mobileButtons = useRef<HTMLElement>(null)
  const [size, setSize] = useState({ width: 1200, height: 800 })
  const [dragging, setDragging] = useState<string | null>(null)
  const [resizing, setResizing] = useState(false)
  const [menu, setMenu] = useState<ToolMenu | null>(null)
  const [mobile, setMobile] = useState<string | null>(null)
  const [visited, setVisited] = useState<ReadonlySet<string>>(() => new Set())
  const closeMenu = useCallback(() => setMenu(null), [])
  const mobileId = useId()
  const compact = !contentOnly && size.width <= 600
  const geometry = dockGeometry(layout, size.width, size.height, contentOnly || compact, Boolean(dragging))
  const visible = contentOnly ? [] : compact ? mobile ? [mobile] : [] : dockSides.flatMap(side => {
    const region = layout.regions[side]
    return region.visible ? region.active : []
  })

  useLayoutEffect(() => {
    const element = root.current!
    const measure = () => {
      const { width, height } = element.getBoundingClientRect()
      if (width > 0 && height > 0) setSize(old => old.width === width && old.height === height ? old : { width, height })
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => {
      observer.disconnect()
      stopResize.current?.()
    }
  }, [])

  useEffect(() => {
    if (root.current) return registerContextMenuSurface(root.current, onContextMenu ? undefined : { selector: '[data-dock-rail] button' })
  }, [onContextMenu])

  useLayoutEffect(() => {
    if (!onResized || stopResize.current) return
    const frame = requestAnimationFrame(onResized)
    return () => cancelAnimationFrame(frame)
  }, [layout, size, contentOnly, onResized])

  useLayoutEffect(() => {
    onVisibleTools?.(visible)
    if (visible.some(id => !visited.has(id))) setVisited(new Set([...visited, ...visible]))
  })
  useEffect(() => { if (!compact) setMobile(null) }, [compact])
  const handledRequest = useRef(request)
  useLayoutEffect(() => {
    if (request === handledRequest.current) return
    handledRequest.current = request
    if (compact && request) {
      if (request.action === 'close') {
        if (mobile === request.id) closeMobile()
      } else setMobile(request.id)
    }
  }, [request, compact, mobile])
  useLayoutEffect(() => { if (mobile && compact) mobilePanel.current?.focus() }, [mobile, compact])

  const closeMobile = useCallback(() => {
    if (mobile === null) return
    setMobile(null)
    mobileButtons.current?.querySelector<HTMLButtonElement>(`[data-mobile-tool="${CSS.escape(mobile)}"]`)?.focus()
  }, [mobile])
  useImperativeHandle(controls, () => ({ closeMobileTool: closeMobile }), [closeMobile])

  function allowDrop(event: React.DragEvent) {
    if (!dragging || !event.dataTransfer.types.includes(dragType)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
  }

  function drop(event: React.DragEvent, side: DockSide, before?: string) {
    if (!dragging || event.dataTransfer.getData(dragType) !== dragging) return
    event.preventDefault()
    event.stopPropagation()
    actions.move(dragging, side, before)
    setDragging(null)
  }

  function resizeGesture(event: React.PointerEvent<HTMLDivElement>, side: DockSide, pair?: ToolPair) {
    if (event.button !== 0) return
    event.preventDefault()
    stopResize.current?.()
    const region = layout.regions[side]
    const axis = pair ? side === 'bottom' ? 'clientX' : 'clientY' : side === 'bottom' ? 'clientY' : 'clientX'
    const origin = event[axis]
    const target = event.currentTarget
    const bounds = target.parentElement!.getBoundingClientRect()
    const weight = (id: string) => region.weights[id] ?? 1
    const pairWeight = pair ? weight(pair[0]) + weight(pair[1]) : 1
    const totalWeight = region.active.reduce((sum, id) => sum + weight(id), 0)
    const length = (side === 'bottom' ? bounds.width : bounds.height) * (pair ? pairWeight / totalWeight : 1)
    const initial = pair ? weight(pair[0]) / pairWeight : side === 'bottom'
      ? bounds.height - BOTTOM_DOCK_RAIL_SIZE : bounds.width - 38
    const maximum = dockPanelLimit(layout, side, size.width, size.height)
    const id = event.pointerId
    function move(next: PointerEvent) {
      if (next.pointerId !== id) return
      if (!(next.buttons & 1)) { finish(); return }
      const delta = next[axis] - origin
      if (pair) actions.split(side, ...pair, initial + delta / Math.max(1, length))
      else actions.resize(side, initial + delta * (side === 'left' ? 1 : -1), maximum)
    }
    function finish() {
      target.removeEventListener('pointermove', move)
      target.removeEventListener('lostpointercapture', finish)
      window.removeEventListener('blur', finish)
      document.removeEventListener('visibilitychange', visibilityChanged)
      if (target.hasPointerCapture(id)) target.releasePointerCapture(id)
      stopResize.current = undefined
      setResizing(false)
      if (target.isConnected) onResized?.()
    }
    function visibilityChanged() { if (document.hidden) finish() }
    stopResize.current = finish
    setResizing(true)
    target.setPointerCapture(id)
    target.addEventListener('pointermove', move)
    target.addEventListener('lostpointercapture', finish, { once: true })
    window.addEventListener('blur', finish)
    document.addEventListener('visibilitychange', visibilityChanged)
  }

  return <div ref={root} className={`${styles.workspace} dock-workspace${resizing ? ' is-resizing' : ''}`} data-react-workbench-dock style={geometry}
    onContextMenu={event => onContextMenu?.(event.nativeEvent)} onKeyDown={event => {
    if (event.key !== 'Escape') return
    setDragging(null)
    if (mobile) closeMobile()
  }}>
    {dockSides.map(side => {
      const region = layout.regions[side]
      const shown = !contentOnly && !compact && region.visible && Boolean(region.tools.length || dragging)
      const opened = region.tools.filter(id => region.active.includes(id))
      const total = opened.reduce((sum, id) => sum + (region.weights[id] ?? 1), 0)
      const grid = opened.map(id => `minmax(0, ${(region.weights[id] ?? 1) / total * opened.length}fr)`).join(' ')
      const toolFor = (id: string) => tools.find(tool => tool.id === id)
      const horizontal = side === 'bottom'
      const direction = side === 'right' ? -1 : 1
      const maximum = dockPanelLimit(layout, side, size.width, size.height)
      let offset = 0
      return <section key={side} hidden={!shown} className={`${styles.region} dock-region ${side}`} data-side={side} aria-label={`${dockSideLabels[side]}工具区`}>
        <nav className={styles.rail} data-dock-rail aria-label={`${dockSideLabels[side]}工具栏`} onDragOver={allowDrop} onDrop={event => drop(event, side)}>
          {region.tools.map(id => {
            const tool = toolFor(id)
            return tool && <button type="button" key={id} draggable aria-label={tool.title} aria-pressed={visible.includes(id)}
              title={`${tool.title}（Ctrl＋单击添加或收起）`} onClick={event => actions.toggle(id, event.ctrlKey || event.metaKey)}
              onContextMenu={event => {
                event.preventDefault()
                event.stopPropagation()
                const bounds = event.currentTarget.getBoundingClientRect()
                setMenu({ id, x: event.clientX || bounds.x, y: event.clientY || bounds.bottom, trigger: event.currentTarget })
              }} onDragStart={event => {
                event.dataTransfer.setData(dragType, id)
                event.dataTransfer.effectAllowed = 'move'
                setDragging(id)
              }} onDragEnd={() => setDragging(null)} onDragOver={allowDrop} onDrop={event => drop(event, side, id)}>
              <WorkbenchDockIcon icon={tool.icon} />{horizontal && <span>{tool.title}</span>}
            </button>
          })}
        </nav>
        <div ref={node => { destinations.current[side] = node }} className={styles.groups} hidden={!opened.length}
          style={horizontal ? { gridTemplateColumns: grid } : { gridTemplateRows: grid }}>
          {opened.slice(0, -1).map((id, index) => {
            const next = opened[index + 1]!
            const weight = region.weights[id] ?? 1
            offset += weight
            const ratio = weight / (weight + (region.weights[next] ?? 1))
            return <div key={id} className={styles.split} role="separator" tabIndex={0}
              aria-label={`调整${toolFor(id)?.title}与${toolFor(next)?.title}比例`}
              aria-orientation={horizontal ? 'vertical' : 'horizontal'} aria-valuemin={10} aria-valuemax={90} aria-valuenow={Math.round(ratio * 100)}
              style={{ [horizontal ? 'left' : 'top']: `${offset / total * 100}%` }} onPointerDown={event => resizeGesture(event, side, [id, next])}
              onDoubleClick={() => actions.split(side, id, next, .5)} onKeyDown={event => {
                const delta = { ArrowDown: .05, ArrowRight: .05, ArrowUp: -.05, ArrowLeft: -.05, Home: 0 }[event.key]
                if (delta === undefined) return
                event.preventDefault()
                actions.split(side, id, next, event.key === 'Home' ? .5 : ratio + delta)
              }} />
          })}
        </div>
        {opened.length > 0 && <div className={styles.edge} role="separator" tabIndex={0} aria-label={`调整${dockSideLabels[side]}区域大小`}
          aria-orientation={horizontal ? 'horizontal' : 'vertical'} aria-valuemin={minimumDockSizes[side]} aria-valuemax={maximumDockSize}
          aria-valuenow={Math.round(region.size)} onPointerDown={event => resizeGesture(event, side)} onKeyDown={event => {
            const delta = { ArrowUp: 20, ArrowDown: -20, ArrowRight: direction * 20, ArrowLeft: -direction * 20 }[event.key]
            if (delta === undefined) return
            event.preventDefault()
            actions.resize(side, region.size + delta, maximum)
          }} />}
        {dragging && <div className={styles.dropZone} onDragOver={allowDrop} onDrop={event => drop(event, side)}>{dockSideLabels[side]}</div>}
      </section>
    })}
    <main className={`${styles.content} reader-content`}>
      {compact && tools.length > 0 && <nav ref={mobileButtons} className={`${styles.mobileBar} mobile-tools-bar`} aria-label="工作台工具">
        {tools.map(tool => <button type="button" key={tool.id} data-mobile-tool={tool.id} title={tool.title} aria-label={tool.title}
          aria-expanded={mobile === tool.id} aria-controls={mobileId} onClick={() => {
            onMobileToolSelected?.(tool.id)
            if (mobile === tool.id) closeMobile()
            else setMobile(tool.id)
          }}>
          <WorkbenchDockIcon icon={tool.icon} /><span>{tool.title}</span>
        </button>)}
      </nav>}
      <section className={styles.pane} inert={compact && Boolean(mobile)}>
        {header}<div className={styles.contentBody} style={{ overflow: contentScroll }}>{children}</div>
      </section>
    </main>
    <div className={`${styles.overlay} mobile-tool-overlay`} hidden={!compact || !mobile}>
      <button type="button" className={styles.backdrop} aria-label="收起工具" tabIndex={-1} onClick={closeMobile} />
      <section id={mobileId} ref={mobilePanel} className={`${styles.mobilePanel} mobile-tool-panel`} aria-label={tools.find(tool => tool.id === mobile)?.title} tabIndex={-1}>
        <header className={styles.heading}><strong>{tools.find(tool => tool.id === mobile)?.title}</strong>
          <button type="button" onClick={closeMobile} aria-label="关闭工具">关闭 ×</button>
        </header>
        <div className={styles.mobileBody} ref={node => { destinations.current.mobile = node }} />
      </section>
    </div>
    {tools.map(tool => {
      if (!visited.has(tool.id) && !visible.includes(tool.id)) return null
      const side = dockSides.find(side => layout.regions[side].tools.includes(tool.id)) ?? tool.position
      const region = layout.regions[side]
      const order = region.tools.filter(id => region.active.includes(id)).indexOf(tool.id) + 1
      return <ToolPane key={tool.id} tool={tool} side={side} compact={compact} open={visible.includes(tool.id)} order={order}
        destination={() => destinations.current[compact ? 'mobile' : side] ?? null} title={renderTitle(tool.id)} actions={renderActions(tool.id)}>
        {renderTool(tool.id, visible.includes(tool.id))}
      </ToolPane>
    })}
    {menu && <ToolMoveMenu {...menu} nested={nestedMoveMenu} side={dockSides.find(side => layout.regions[side].tools.includes(menu.id)) ?? 'left'}
      title={tools.find(tool => tool.id === menu.id)?.title ?? ''} close={closeMenu} move={side => actions.move(menu.id, side)} />}
  </div>
}

function ToolPane({ tool, side, compact, open, order, destination, title, actions, children }: {
  tool: DockTool
  side: DockSide
  compact: boolean
  open: boolean
  order: number
  destination(): HTMLDivElement | null
  title: ReactNode
  actions: ReactNode
  children: ReactNode
}) {
  // The portal container belongs to the tool. Moving it preserves the editor DOM,
  // its scroll position and the component instance even across the mobile breakpoint.
  const [container] = useState(() => document.createElement('div'))
  useLayoutEffect(() => () => container.remove(), [container])
  useLayoutEffect(() => {
    const target = destination()
    if (target && container.parentElement !== target) target.append(container)
    container.className = styles.toolContainer!
    container.hidden = !open
    container.style.gridRow = String(compact || side === 'bottom' ? 1 : Math.max(1, order))
    container.style.gridColumn = String(compact || side !== 'bottom' ? 1 : Math.max(1, order))
  })
  const showDefaultTitle = !compact && side !== 'bottom'
  return createPortal(<section className={styles.pane} aria-label={tool.title} data-dock-tool={tool.id}>
    {(showDefaultTitle || title || actions) && <header className={styles.heading}>
      {title ? <span className={styles.title}>{title}</span> : showDefaultTitle && <strong>{tool.title}</strong>}
      {actions}
    </header>}
    <div className={styles.toolBody}>{children}</div>
  </section>, container)
}

function WorkbenchDockIcon({ icon }: { icon: DockTool['icon'] }) {
  if (typeof icon === 'object') return <img src={icon.src} alt="" draggable={false} />
  if (icon === 'bilibili') return <img src={bilibiliLogo} data-icon={icon} alt="" draggable={false} />
  const paths: Partial<Record<typeof icon, string>> = {
    lotus: 'M12 18C7 15 7 9 12 4c5 5 5 11 0 14ZM12 18C6 19 3 15 3 10c4 0 7 3 9 8ZM12 18c6 1 9-3 9-8-4 0-7 3-9 8ZM5 21h14',
    subtitles: 'M6 10h4m4 0h4M6 14h7m3 0h2',
    chat: 'M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-5 3v-3a2 2 0 0 1-2-2V6a2 2 0 0 1 3-2Z',
    'aside-chat': 'M4 3h12a2 2 0 0 1 2 2v8H8l-5 3V5a2 2 0 0 1 1-2ZM10 17v2h7l4 3V10M7 8h7',
    skill: 'M14 4a6 6 0 0 0-7 8L3 16a3 3 0 0 0 5 5l5-5a6 6 0 0 0 7-8l-4 4-4-4 4-4ZM6 18h.01',
    instructions: 'm7 9 3 3-3 3M13 15h4',
    memory: 'M12 5C10 2 6 3 6 6C2 6 2 11 4 12C2 15 4 19 7 18C7 22 12 22 12 18V5ZM12 5C14 2 18 3 18 6C22 6 22 11 20 12C22 15 20 19 17 18C17 22 12 22 12 18M6 6c0 2 1 3 3 3M4 12h3M7 18v-3M18 6c0 2-1 3-3 3M20 12h-3M17 18v-3',
    context: 'm10.5 7.5-4 8M13.5 7.5l4 8M8 18h8',
    calendar: 'M4 5h16v16H4zM8 3v4M16 3v4M4 10h16M8 14h2M14 14h2M8 17h2M14 17h2',
    bookmark: 'M6 4h12v16l-6-4-6 4V4z',
    memo: 'M5 4h14v11l-5 5H5zM14 20v-5h5M8 8h8M8 12h6',
    library: 'M3 4h5v16H3zM8 4h5v16H8zM15 5l4-1 4 15-4 1zM4 8h3M9 8h3',
    document: 'M5 3h11l3 3v15H5zM8 8h8M8 12h8M8 16h6',
    search: 'M15.8 15.8 21 21M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0Z',
    outline: 'M4 5h16M8 10h12M8 15h12M4 20h16M3 10h1M3 15h1',
    ocr: 'M8 3H4v4m12-4h4v4M4 17v4h4m12-4v4h-4M8 9h8m-4 0v7',
    'view-grid': 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
    filter: 'M3.5 5h17L14 12.5V18l-4 2v-7.5z',
    todo: 'm8 12 3 3 5-6',
    agent: 'M12 4v4M9 13h.01M15 13h.01M9.5 16h5M3 12v3M21 12v3',
    wrench: 'M14 4a6 6 0 0 0-7 8L3 16a3 3 0 0 0 5 5l5-5a6 6 0 0 0 7-8l-4 4-4-4 4-4ZM6 18h.01',
    settings: 'm9 3 6 0 .5 3 2 1.2 2.8-1 3 5.2-2.3 2v2.3l2.3 2-3 5.2-2.8-1-2 1.2-.5 3H9l-.5-3-2-1.2-2.8 1-3-5.2 2.3-2v-2.3l-2.3-2 3-5.2 2.8 1 2-1.2Z',
  }
  return <svg viewBox="0 0 24 24" aria-hidden="true" data-icon={icon} stroke="currentColor" fill="none" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
    {icon === 'instructions' && <rect x="3" y="4" width="18" height="16" rx="2" />}
    {icon === 'context' && <><circle cx="12" cy="5" r="3" /><circle cx="5" cy="18" r="3" /><circle cx="19" cy="18" r="3" /></>}
    {icon === 'settings' && <circle cx="12" cy="12" r="3" />}
    {icon === 'subtitles' && <rect x="3" y="5" width="18" height="14" rx="2" />}
    {icon === 'chat' && <path d="M7 11h.01M12 11h.01M17 11h.01" strokeWidth="2.5" />}
    {icon === 'todo' && <rect x="4" y="4" width="16" height="16" rx="3" />}
    {icon === 'agent' && <rect x="5" y="8" width="14" height="11" rx="2" />}
    <path d={paths[icon] ?? 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18ZM12 10v7M12 7v.1'}
      transform={icon === 'settings' ? 'translate(2 0) scale(.83)' : undefined} />
  </svg>
}
