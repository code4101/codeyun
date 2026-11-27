import React, { Fragment, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import type { NoteNode } from '@/api/noteRepository'
import { adaptiveTimelineLanes, denseTimelineWindow, labelTimelineTicks, layoutTimeline, splitTimelineTracks, timelineTrackHeight } from '@/features/notes/noteTimeline'
import styles from './timelineNotes.module.css'

export type TimelineAxisCount = 1 | 2 | 3
export type TimelineGroupBy = 'category' | 'form'

export interface TimelinePresentation {
  color(note: NoteNode): string
  groupLabel(group: TimelineGroupBy, key: string): string
}

interface Props {
  notes: NoteNode[]
  selected: string
  total: number
  loading: boolean
  failed: boolean
  ready: boolean
  axisCount: TimelineAxisCount
  groupBy: TimelineGroupBy
  presentation: TimelinePresentation
  onPreferences(count: TimelineAxisCount, groupBy: TimelineGroupBy): void
  onSelect(id: string): void
  onReload(): void
}

const DAY = 86400000
const AXIS_Y = 110
const INITIAL_SPAN = 30 * DAY
const densityOptions = ['疏朗', '适中', '丰富', '紧凑']
const formatDate = (time: number) => new Date(time).toLocaleDateString('zh-CN')

function zoomTimeline(viewport: { center: number; span: number }, factor: number, anchor = 0.5) {
  const span = Math.max(DAY / 24, Math.min(365250 * DAY, viewport.span * factor))
  return { center: viewport.center + (anchor - 0.5) * (viewport.span - span), span }
}

export function TimelineNotes({
  notes, selected, total, loading, failed, ready, axisCount, groupBy, presentation, onPreferences, onSelect, onReload,
}: Props) {
  const surface = useRef<HTMLDivElement>(null)
  const drag = useRef<{ id: number; startX: number; center: number } | null>(null)
  const initialized = useRef(false)
  const [size, setSize] = useState({ width: 900, height: 500 })
  const [{ center, span }, setViewport] = useState(() => ({ center: Date.now(), span: INITIAL_SPAN }))
  const [density, setDensity] = useState(3)
  const { width, height } = size
  const start = center - span / 2
  const cardWidth = density === 4 ? 132 : 176
  const rowHeight = density === 4 ? 64 : 76
  const tracks = useMemo(() => splitTimelineTracks(notes, axisCount, note => groupBy === 'form'
    ? note.note_form || 'general' : note.primary_category || note.node_type || 'general'), [notes, axisCount, groupBy])
  const trackLayouts = useMemo(() => {
    let axisY = AXIS_Y
    const counts = tracks.map(track => track.notes.filter(note => note.start_at >= start && note.start_at <= start + span).length)
    const lanes = adaptiveTimelineLanes(height - AXIS_Y - 24, counts, rowHeight, density)
    return tracks.map((track, index) => {
      const items = layoutTimeline(track.notes, start, span, width, lanes[index]!, cardWidth)
      const top = axisY
      axisY += timelineTrackHeight(items.map(item => item.lane), rowHeight)
      return { ...track, axisY: top, bottom: axisY, visibleCount: counts[index]!, items }
    })
  }, [tracks, start, span, width, height, rowHeight, density, cardWidth])
  const canvasHeight = Math.max(height, 280, (trackLayouts[trackLayouts.length - 1]?.bottom ?? AXIS_Y) + 24)
  const inRange = trackLayouts.reduce((count, track) => count + track.visibleCount, 0)
  const displayed = trackLayouts.reduce((count, track) => count + track.items.length, 0)
  const todayX = (Date.now() - start) / span * width
  const ticks = useMemo(() => {
    const count = Math.max(2, Math.floor(width / 130))
    const positions = Array.from({ length: count }, (_, index) => {
      const x = (index + 0.5) * width / count
      return { x, time: start + x / width * span }
    })
    const labels = labelTimelineTicks(positions.map(tick => tick.time), span)
    return positions.map((tick, index) => ({ ...tick, ...labels[index]! }))
  }, [width, start, span])

  useLayoutEffect(() => {
    const element = surface.current!
    const observer = new ResizeObserver(([entry]) => {
      const rect = entry?.contentRect
      if (rect && rect.width > 0 && rect.height > 0) {
        setSize(previous => previous.width === rect.width && previous.height === rect.height
          ? previous : { width: rect.width, height: rect.height })
      }
    })
    observer.observe(element)
    function wheel(event: WheelEvent) {
      event.preventDefault()
      const step = event.deltaMode === 1 ? 16 : 1
      if (event.shiftKey) {
        element.scrollTop += (event.deltaY || event.deltaX) * step
        return
      }
      const rect = element.getBoundingClientRect()
      const anchor = Math.max(0, Math.min(1, (event.clientX - rect.left) / Math.max(1, element.clientWidth)))
      const factor = Math.exp(Math.max(-0.5, Math.min(0.5, event.deltaY * step * 0.002)))
      setViewport(previous => zoomTimeline(previous, factor, anchor))
    }
    element.addEventListener('wheel', wheel, { passive: false })
    return () => { observer.disconnect(); element.removeEventListener('wheel', wheel) }
  }, [])
  useLayoutEffect(() => {
    if (!ready || initialized.current) return
    initialized.current = true
    const focused = denseTimelineWindow(notes, INITIAL_SPAN)
    if (focused) setViewport(focused)
  }, [notes, ready])
  useLayoutEffect(() => {
    if (surface.current) surface.current.scrollTop = 0
  }, [axisCount, groupBy])

  function fit() {
    if (!notes.length) return
    let min = Infinity, max = -Infinity
    for (const note of notes) { min = Math.min(min, note.start_at); max = Math.max(max, note.start_at) }
    setViewport({ center: (min + max) / 2, span: Math.max(DAY, (max - min) * 1.15) })
  }
  function focusContent() {
    const focused = denseTimelineWindow(notes, INITIAL_SPAN)
    if (focused) setViewport(focused)
    if (surface.current) surface.current.scrollTop = 0
  }
  function zoom(factor: number) { setViewport(previous => zoomTimeline(previous, factor)) }

  return <section className={styles.view} aria-label="笔记时间轴" aria-busy={loading}>
    <div className={styles.toolbar}>
      <div><strong>时间轴</strong><span className={styles.hint}>滚轮缩放 · 拖动平移 · 点击编辑</span></div>
      <div className={styles.actions}>
        <button type="button" aria-label="缩小时间轴" onClick={() => zoom(1.6)}>−</button>
        <button type="button" aria-label="放大时间轴" onClick={() => zoom(1 / 1.6)}>＋</button>
        <button type="button" onClick={fit}>全景</button>
        <button type="button" onClick={focusContent}>内容密集区</button>
        <button type="button" onClick={() => setViewport(previous => ({ ...previous, center: Date.now() }))}>今天</button>
        <select aria-label="时间轴数量" value={axisCount}
          onChange={event => onPreferences(Number(event.currentTarget.value) as TimelineAxisCount, groupBy)}>
          {([1, 2, 3] as const).map(count => <option key={count} value={count}>{count} 条时间轴</option>)}
        </select>
        {axisCount > 1 && <select aria-label="时间轴分组方式" value={groupBy}
          onChange={event => onPreferences(axisCount, event.currentTarget.value as TimelineGroupBy)}>
          <option value="category">按分类拆分</option>
          <option value="form">按形态拆分</option>
        </select>}
        <select aria-label="节点密度" value={density} onChange={event => setDensity(Number(event.currentTarget.value))}>
          {densityOptions.map((label, index) => <option key={label} value={index + 1}>{label}</option>)}
        </select>
        <button type="button" disabled={loading} onClick={onReload}>刷新</button>
      </div>
    </div>
    <div className={styles.summary}>
      <span>{formatDate(start)} — {formatDate(start + span)} · 范围内 {inRange} 条 · 展示 {displayed} 条 · 避让隐藏 {inRange - displayed} 条</span>
      <span>{axisCount > 1 ? '各轴同步缩放 · Shift + 滚轮上下浏览 · ' : ''}已载入 {notes.length} / {total} 条</span>
    </div>
    {!loading && notes.length > 0 && inRange < 5 && <div className={styles.sparseHint}>
      当前时段内容较少，增加密度不会增加笔记。<button type="button" onClick={focusContent}>转到内容密集区</button>
    </div>}
    <div ref={surface} className={styles.surface} tabIndex={0} role="region"
      aria-label="笔记时间轴，左右键平移，加减键缩放" data-overflow={canvasHeight > height}
      onPointerDown={event => {
        if (event.button !== 0 || drag.current) return
        drag.current = { id: event.pointerId, startX: event.clientX, center }
        event.currentTarget.setPointerCapture(event.pointerId)
      }}
      onPointerMove={event => {
        const origin = drag.current
        if (origin?.id !== event.pointerId) return
        const shift = (event.clientX - origin.startX) / width
        setViewport(previous => ({ ...previous, center: origin.center - shift * previous.span }))
      }}
      onPointerUp={event => {
        if (drag.current?.id === event.pointerId) drag.current = null
        if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId)
      }}
      onLostPointerCapture={event => { if (drag.current?.id === event.pointerId) drag.current = null }}
      onPointerCancel={event => { if (drag.current?.id === event.pointerId) drag.current = null }}
      onKeyDown={event => {
        if (event.target !== event.currentTarget) return
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
          event.preventDefault()
          const direction = event.key === 'ArrowLeft' ? -1 : 1
          setViewport(previous => ({ ...previous, center: previous.center + direction * previous.span / 5 }))
        } else if (['+', '=', '-'].includes(event.key)) {
          event.preventDefault()
          zoom(event.key === '-' ? 1.6 : 1 / 1.6)
        }
      }}>
      <div className={styles.canvas} data-compact={density === 4}
        style={{ height: canvasHeight, '--card-width': `${cardWidth}px`, '--card-height': `${rowHeight - 16}px` } as CSSProperties}>
        {ticks.map(tick => <div key={tick.time} className={styles.tick} style={{ left: tick.x }} title={tick.fullLabel} aria-label={tick.fullLabel}>
          {tick.context && <span className={styles.tickContext}>{tick.context}</span>}
          <span>{tick.label}</span>
        </div>)}
        {trackLayouts.map((track, index) => {
          const labels = track.keys.map(key => presentation.groupLabel(groupBy, key))
          const label = axisCount === 1 ? '全部节点' : track.remainder ? '其他分组' : labels[0] || '暂无分组'
          return <Fragment key={index}>
            <div className={styles.axis} style={{ top: track.axisY }} />
            <span className={styles.trackLabel} style={{ top: track.axisY - 24 }} title={labels.join('、')}>
              {label} <small>当前 {track.visibleCount} 条 · 已载入 {track.notes.length} 条</small>
            </span>
            {track.items.map(({ note, x, left, lane, importance }) => {
              const id = String(note.id)
              const active = selected === id
              const color = presentation.color(note)
              const radius = Math.max(6, Math.min(22, 9 + importance * 1.5))
              return <div key={id} className={styles.node} data-active={active}>
                <div className={styles.stem} aria-hidden="true"
                  style={{ left: x, top: track.axisY, height: 24 + lane * rowHeight, background: color }} />
                <i className={styles.dot} aria-hidden="true"
                  style={{ left: x, top: track.axisY, width: radius, height: radius, background: color }} />
                <button type="button" className={styles.card} aria-pressed={active}
                  style={{ left, top: track.axisY + 24 + lane * rowHeight, borderTopColor: color }}
                  title={`${note.title}\n${formatDate(note.start_at)} · 权重 ${note.weight}`}
                  onPointerDown={event => event.stopPropagation()} onClick={() => onSelect(id)}>
                  <strong>{note.title || '无标题'}</strong>
                </button>
              </div>
            })}
          </Fragment>
        })}
        {todayX >= 0 && todayX <= width && <div className={styles.today} style={{ left: todayX }}><span>今天</span></div>}
        {!loading && displayed === 0 && <div className={styles.empty}>
          {failed ? '加载失败，请点击刷新重试' : notes.length ? '这段时间暂无节点，拖动探索或返回全景' : '暂无笔记，创建带起始时间的节点后会显示在这里'}
        </div>}
        <div className={styles.scale}>{Math.max(1, Math.round(span / DAY))} 天视野</div>
      </div>
    </div>
    {loading && <div className={styles.loading} role="status">正在加载时间轴…</div>}
  </section>
}
