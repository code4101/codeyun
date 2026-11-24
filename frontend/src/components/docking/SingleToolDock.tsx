import React, { useCallback, useId, useLayoutEffect, useRef, useState, type DragEvent, type PointerEvent, type ReactNode } from 'react'
import { dockGeometry, dockPanelLimit } from './dockGeometry'
import { dockSideLabels, dockSides, isDockToolVisible, locateTool, maximumDockSize, minimumDockSizes, type DockSide } from './dockLayout'
import type { ReactDockState } from './reactDockState'
import { ToolMoveMenu } from './ToolMoveMenu'
import styles from './singleToolDock.module.css'

const dockDragType = 'text/x-codeyun-dock'
type MenuPosition = { x: number; y: number; trigger: HTMLButtonElement }
type ResizeSession = { id: number; coordinate: number; size: number }

/** One tool view stays mounted through rail collapse, movement, and viewport changes. */
export function SingleToolDock({ dock, children, panel }: { dock: ReactDockState; children: ReactNode; panel: ReactNode }) {
  const panelId = useId()
  const root = useRef<HTMLDivElement>(null)
  const panelElement = useRef<HTMLElement>(null)
  const resize = useRef<ResizeSession | null>(null)
  const [size, setSize] = useState({ width: 1200, height: 800 })
  const [dragging, setDragging] = useState(false)
  const [menu, setMenu] = useState<MenuPosition | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  const { layout, tool } = dock
  const side = locateTool(layout, tool.id) ?? tool.position
  const open = isDockToolVisible(layout, tool.id)
  const direction = side === 'left' ? 1 : -1
  const maximum = dockPanelLimit(layout, side, size.width, size.height)
  const resizeAxis = side === 'bottom' ? 'clientY' : 'clientX'

  useLayoutEffect(() => {
    const node = root.current
    if (!node) return
    const measure = () => {
      const { width, height } = node.getBoundingClientRect()
      if (width > 0 && height > 0) setSize(previous => previous.width === width && previous.height === height ? previous : { width, height })
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(node)
    return () => observer.disconnect()
  }, [])

  function startResize(event: PointerEvent<HTMLDivElement>) {
    const bounds = panelElement.current?.getBoundingClientRect()
    if (event.button !== 0 || !bounds) return
    event.preventDefault()
    resize.current = { id: event.pointerId, coordinate: event[resizeAxis], size: side === 'bottom' ? bounds.height : bounds.width }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  function continueResize(event: PointerEvent<HTMLDivElement>) {
    const session = resize.current
    if (session?.id !== event.pointerId) return
    if (!(event.buttons & 1)) { resize.current = null; return }
    dock.resize(side, session.size + (event[resizeAxis] - session.coordinate) * direction, maximum)
  }

  function allowDrop(event: DragEvent) {
    if (!dragging || !event.dataTransfer.types.includes(dockDragType)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
  }

  function drop(event: DragEvent, destination: DockSide) {
    if (!dragging || event.dataTransfer.getData(dockDragType) !== tool.id) return
    event.preventDefault()
    dock.move(destination)
    setDragging(false)
  }

  const geometry = dockGeometry(layout, size.width, size.height, false, dragging)
  return <div ref={root} className={styles.workspace} style={geometry} onKeyDown={event => {
    if (event.key === 'Escape') setDragging(false)
  }}>
    <div className={styles.content} data-dock-content>{children}</div>
    <aside id={panelId} ref={panelElement} className={styles.panel} data-dock-tool={tool.id} data-side={side} hidden={!open} aria-label={tool.title}>
      {side !== 'bottom' && <header className={styles.panelHeading}>{tool.title}</header>}
      <div className={styles.panelScroll}>{panel}</div>
      <div className={styles.separator} tabIndex={0} role="separator" aria-label={`调整${dockSideLabels[side]}区域大小`}
        aria-orientation={side === 'bottom' ? 'horizontal' : 'vertical'} aria-valuemin={minimumDockSizes[side]}
        aria-valuemax={maximumDockSize} aria-valuenow={Math.round(layout.regions[side].size)}
        onPointerDown={startResize} onPointerMove={continueResize} onLostPointerCapture={() => { resize.current = null }}
        onKeyDown={event => {
          const step = { ArrowUp: 20, ArrowDown: -20, ArrowRight: direction * 20, ArrowLeft: -direction * 20 }[event.key]
          if (step === undefined) return
          event.preventDefault()
          dock.resize(side, layout.regions[side].size + step)
        }} />
    </aside>
    {dockSides.map(destination => layout.regions[destination].visible && (destination === side || dragging) &&
      <nav key={destination} className={styles.rail} data-side={destination} aria-label={`${dockSideLabels[destination]}工具栏`}
        onDragOver={allowDrop} onDrop={event => drop(event, destination)}>
        {destination === side && <button type="button" draggable aria-label={tool.title} aria-controls={panelId} aria-pressed={open}
          onClick={dock.toggle} onContextMenu={event => {
            event.preventDefault()
            const bounds = event.currentTarget.getBoundingClientRect()
            setMenu({ x: event.clientX || bounds.left, y: event.clientY || bounds.bottom, trigger: event.currentTarget })
          }} onDragStart={event => {
            event.dataTransfer.setData(dockDragType, tool.id)
            event.dataTransfer.effectAllowed = 'move'
            setDragging(true)
          }} onDragEnd={() => setDragging(false)}>
          <i className={styles.info} aria-hidden="true">i</i>{destination === 'bottom' && <span>{tool.title}</span>}
        </button>}
      </nav>)}
    {dragging && dockSides.map(destination => layout.regions[destination].visible &&
      <div key={destination} className={styles.dropZone} data-side={destination} onDragOver={allowDrop}
        onDrop={event => drop(event, destination)}>{dockSideLabels[destination]}</div>)}
    {menu && <ToolMoveMenu {...menu} side={side} title={tool.title} close={closeMenu} move={dock.move} />}
  </div>
}
