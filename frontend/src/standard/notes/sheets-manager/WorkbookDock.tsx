import React, { useEffect, useRef, type ReactNode } from 'react'
import {
  bounded, dockSideLabels, minimumDockSizes, moveDockTool, selectDockTool,
  type DockLayout, type DockSide, type DockTool,
} from '@/components/docking/dockLayout'

export const workbookDockTools = [
  { id: 'files', title: '工作簿', icon: 'library', position: 'left', open: true },
  { id: 'details', title: '工作簿信息', icon: 'document', position: 'right' },
] as const satisfies readonly DockTool[]

const toolById = Object.fromEntries(workbookDockTools.map(tool => [tool.id, tool]))

export function WorkbookDock({ layout, update, views, children }: {
  layout: DockLayout
  update: (mutate: (layout: DockLayout) => void) => void
  views: Record<string, ReactNode>
  children: ReactNode
}) {
  const dock = useRef<HTMLDivElement>(null)
  const dragged = useRef('')
  function resize(side: DockSide, size: number) {
    const available = side === 'bottom' ? dock.current?.clientHeight : dock.current?.clientWidth
    update(value => {
      const region = value.regions[side]
      region.size = bounded(size, region.size, minimumDockSizes[side], Math.max(minimumDockSizes[side], (available ?? 480) * .55))
    })
  }
  function renderRegion(side: DockSide) {
    const { active, tools, visible, size, weights } = layout.regions[side]
    const open = visible && active.length > 0
    return <div className={`workbook-dock-region is-${side}`} data-open={open}
      onDragOver={event => { if (dragged.current) event.preventDefault() }}
      onDrop={event => {
        if (!dragged.current) return
        event.preventDefault()
        const id = dragged.current
        update(value => moveDockTool(value, id, side))
        dragged.current = ''
      }}>
      <div className="workbook-dock-bar" hidden={!tools.length}>
        {tools.map(id => <button type="button" key={id} aria-label={toolById[id]?.title} title={toolById[id]?.title} draggable
          aria-pressed={open && active.includes(id)}
          onClick={event => update(value => selectDockTool(value, id, event.shiftKey || event.ctrlKey))}
          onDragStart={event => { dragged.current = id; event.dataTransfer.setData('text/plain', id) }}
          onDragEnd={() => { dragged.current = '' }}>{id === 'files' ? '▤' : 'ⓘ'}</button>)}
      </div>
      {open && <div className="workbook-dock-surface"
        style={side === 'bottom' ? { height: size } : { width: size }}>
        {active.map(id => <section key={id} aria-label={toolById[id]?.title} style={{ flexGrow: weights[id] ?? 1 }}>{views[id]}</section>)}
      </div>}
      {open && <div role="separator" tabIndex={0} className="workbook-dock-resize"
        aria-label={`调整${dockSideLabels[side]}面板大小`} aria-orientation={side === 'bottom' ? 'horizontal' : 'vertical'}
        onPointerDown={event => {
          const element = event.currentTarget
          element.setPointerCapture(event.pointerId)
          const origin = side === 'bottom' ? event.clientY : event.clientX
          element.onpointermove = move => {
            const position = side === 'bottom' ? move.clientY : move.clientX
            resize(side, size + (position - origin) * (side === 'left' ? 1 : -1))
          }
          element.onlostpointercapture = () => { element.onpointermove = null }
        }} onKeyDown={event => {
          if (!['ArrowLeft', 'ArrowRight', 'ArrowDown', 'ArrowUp'].includes(event.key)) return
          event.preventDefault()
          resize(side, size + (event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -12 : 12))
        }} />}
    </div>
  }
  return <div className="dock-workspace workbook-dock" ref={dock}>
    <div className="workbook-dock-main">
      {renderRegion('left')}
      <div className="workbook-dock-content">{children}</div>
      {renderRegion('right')}
    </div>
    {renderRegion('bottom')}
  </div>
}

/** Measure actual content separately so scroll-end space never creates overflow on its own. */
export function WorkbookScroll({ className, children }: { className: string; children: ReactNode }) {
  const viewport = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!viewport.current || !content.current) return
    const target = viewport.current
    const inner = content.current
    function measure() {
      target.style.setProperty('--sheet-scroll-tail', inner.offsetHeight > target.clientHeight ? `${Math.round(target.clientHeight * .2)}px` : '0px')
      const width = inner.offsetWidth > target.clientWidth ? inner.offsetWidth + target.clientWidth * .2 : target.clientWidth
      target.style.setProperty('--sheet-scroll-extent', `${Math.round(width)}px`)
    }
    const observer = new ResizeObserver(measure)
    observer.observe(target)
    observer.observe(inner)
    measure()
    return () => observer.disconnect()
  }, [])
  return <div ref={viewport} className={`workbook-scroll ${className}`}><div ref={content} className="workbook-scroll-inner">{children}</div></div>
}
