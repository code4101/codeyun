import React, { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { CalendarMonthGrid } from './CalendarMonthGrid'
import { CalendarSummaryGrid } from './CalendarSummaryGrid'
import { CalendarToolbar } from './CalendarToolbar'
import { calendarLayoutModes, type CalendarLayout, type CalendarWorkspaceModel } from './calendarWorkspaceModel'
import './calendarWorkspace.css'

const NoteProgramBar = lazy(() => import('@/features/notes/components/NoteProgramBar')
  .then(({ NoteProgramBar }) => ({ default: NoteProgramBar })))

const noop = () => {}
interface MenuAnchor { x: number; y: number; date?: Date }

export function CalendarWorkspace({ model }: { model: CalendarWorkspaceModel }) {
  const { active, toolbar, grid, layout, compact, filters, dayActions, loading, setDaySize } = model
  const month = 'month' in grid
  const [menu, setMenu] = useState<MenuAnchor>()
  const closeMenu = () => setMenu(undefined)
  useEffect(() => {
    if (!active || !month) { setMenu(undefined); return }
    if (!menu) return
    const close = () => setMenu(undefined)
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('scroll', close, true)
    window.addEventListener('keydown', onKey)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('keydown', onKey)
    }
  }, [active, month, menu])
  const workspace = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = workspace.current
    if (!element || !month || !active) return
    const measure = () => {
      const content = element.querySelector<HTMLElement>('.day-content')
      const weekHeights: number[] = []
      const cells = element.querySelectorAll<HTMLElement>('.days-grid > .day-cell')
      for (let start = 0; start < cells.length; start += 7) {
        let available = Infinity
        for (let index = start; index < Math.min(start + 7, cells.length); index++) {
          const cell = cells[index]
          if (cell.classList.contains('is-compact-expanded')) continue
          const dayContent = cell.querySelector<HTMLElement>('.day-content')
          if (dayContent) available = Math.min(available, dayContent.clientHeight)
        }
        if (Number.isFinite(available)) weekHeights.push(available)
      }
      // clientWidth excludes the reserved scrollbar gutter in fixed-height weeks.
      setDaySize(content ? content.clientWidth - 2 : (element.clientWidth - 2) / 7 - 8, weekHeights)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    const gridElement = element.querySelector<HTMLElement>('.days-grid')
    if (gridElement) observer.observe(gridElement)
    return () => observer.disconnect()
  }, [setDaySize, month, layout, compact, active, grid])
  const filterBar = filters && (!toolbar.workbench || filters.target) && (
    <div hidden={!active} className={toolbar.workbench ? 'calendar-front-filter workbench-filter' : 'calendar-front-filter'}>
      <Suspense fallback={<div className="note-program-bar-placeholder" aria-hidden="true" />}>
        {toolbar.workbench && <NoteProgramBar modelValue={filters.draft} fieldOptions={filters.fields}
          title="加载筛选" hintText="" applyText="执行" resetText="默认配置" inlineRules enableFullText loading={loading}
          onChange={filters.setDraft} onApply={filters.applyDraft} onReset={filters.resetDraft} />}
        <NoteProgramBar modelValue={filters.view} fieldOptions={filters.fields}
          title={toolbar.workbench ? '显示筛选' : '前端筛选'} helpText={filters.help} inlineRules={toolbar.workbench}
          hintText="" applyText="" resetText="默认配置" onChange={filters.setView} onApply={noop} onReset={filters.resetView} />
      </Suspense>
    </div>
  )
  const workspaceClass = ['calendar-workspace', month && 'calendar-workspace--month',
    month && layout === 'expanded' && 'calendar-workspace--expanded', month && compact && 'calendar-workspace--compact']
    .filter(Boolean).join(' ')
  return <div className={toolbar.workbench ? 'calendar-notes-layout is-workbench' : 'calendar-notes-layout'}>
    <div className="calendar-toolbar-section"><CalendarToolbar {...toolbar} /></div>
    {filterBar && filters?.target ? createPortal(filterBar, filters.target) : filterBar}
    <div className={workspaceClass} ref={workspace}>
      <div className="calendar-main-view">
        {'month' in grid ? <CalendarMonthGrid {...grid.month} onContext={(event, date) => setMenu({ x: event.clientX, y: event.clientY, date })} /> : <div className="calendar-summary-layout" aria-busy={loading}>
          <CalendarSummaryGrid {...grid.summary} />
          {loading && <span className="calendar-summary-loading" role="status">正在加载日历…</span>}
        </div>}
      </div>
    </div>
    {active && month && menu && <CalendarDayMenu anchor={menu} actions={dayActions} layout={layout} compact={compact} close={closeMenu} />}
  </div>
}

function CalendarDayMenu({ anchor, actions, layout, compact, close }: {
  anchor: MenuAnchor
  actions: CalendarWorkspaceModel['dayActions']
  close: () => void
  layout: CalendarLayout
  compact: boolean
}) {
  const ref = useRef<HTMLDivElement>(null)
  const { x, y, date } = anchor
  useLayoutEffect(() => {
    const element = ref.current
    if (!element) return
    element.style.left = `${Math.max(4, Math.min(x, window.innerWidth - element.offsetWidth - 4))}px`
    element.style.top = `${Math.max(4, Math.min(y, window.innerHeight - element.offsetHeight - 4))}px`
  }, [anchor, actions.allowCreate, x, y])
  // Stop the native window dismissal listener as well as React parent handlers.
  return <div ref={ref} className="day-context-menu" role="menu" aria-label="日历操作"
    onClick={event => event.stopPropagation()}>
    <div className="day-context-menu-heading">周高</div>
    {calendarLayoutModes.map(mode => <button key={mode.value} type="button" className="day-context-menu-item"
      role="menuitemradio" aria-checked={layout === mode.value} title={mode.description} onClick={() => { close(); actions.setLayout(mode.value) }}>
      <span className="layout-check">{layout === mode.value ? '✓' : ''}</span>{mode.label}
    </button>)}
    <div className="day-context-menu-divider" />
    <div className="day-context-menu-heading">条目排列</div>
    <button type="button" className="day-context-menu-item" role="menuitemcheckbox" aria-checked={compact}
      onClick={() => { close(); actions.setCompact(!compact) }}>
      <span className="layout-check">{compact ? '✓' : ''}</span>紧凑排布
    </button>
    {actions.allowCreate && date && <>
      <div className="day-context-menu-divider" />
      <button type="button" className="day-context-menu-item" onClick={() => { close(); actions.create(date, 'html') }}>新建 HTML 节点</button>
      <button type="button" className="day-context-menu-item" onClick={() => { close(); actions.create(date, 'plate') }}>新建 Plate 节点</button>
      <button type="button" className="day-context-menu-item" disabled={actions.importing} onClick={() => { close(); actions.importDiary(date) }}>整理灵网日记</button>
    </>}
  </div>
}
