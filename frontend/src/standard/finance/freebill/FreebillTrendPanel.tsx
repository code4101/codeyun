import React, { useLayoutEffect, useMemo, useRef } from 'react'
import type { FreebillStandardDirection, FreebillStandardNature, FreebillTrendGranularity } from '@/api/freebill'
import { buildTrendChartOption, createTrendChart } from './trendChart'
import {
  FREEBILL_TREND_GRANULARITIES,
  FREEBILL_TREND_NATURES,
  FREEBILL_TREND_UNIT_LABELS,
  getTrendPeriods,
  type FreebillTrendView,
} from './trendPresentation'

export interface FreebillTrendActions {
  changeGranularity: (granularity: FreebillTrendGranularity) => void
  changeNature: (nature: FreebillStandardNature) => void
  zoom: (event: WheelEvent) => void
  showRecords: (period: string, direction: FreebillStandardDirection) => void
}

export function FreebillTrendPanel({ view, actions }: { view: FreebillTrendView; actions: FreebillTrendActions }) {
  const { items, granularity, nature } = view
  const periods = useMemo(() => getTrendPeriods(items, granularity), [items, granularity])
  const chartHost = useRef<HTMLDivElement>(null)
  const chart = useRef<ReturnType<typeof createTrendChart> | null>(null)
  const hasPeriods = periods.length > 0

  useLayoutEffect(() => {
    const host = chartHost.current
    if (!hasPeriods || !host) return
    const instance = createTrendChart(host)
    chart.current = instance
    const resize = new ResizeObserver(() => instance.resize())
    resize.observe(host)
    host.addEventListener('wheel', actions.zoom, { passive: false })
    return () => {
      host.removeEventListener('wheel', actions.zoom)
      resize.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [hasPeriods, actions.zoom])

  useLayoutEffect(() => {
    const instance = chart.current
    if (!instance) return
    function selectPeriod(point: { componentType?: string; seriesName?: string; dataIndex?: number }) {
      const period = periods[Number(point.dataIndex)]
      const direction = point.seriesName
      if (point.componentType === 'series' && period && (direction === '支出' || direction === '收入' || direction === '收支')) {
        actions.showRecords(period.month, direction)
      }
    }
    instance.on('click', selectPeriod)
    instance.setOption(buildTrendChartOption(periods, nature), true)
    instance.resize()
    return () => { instance.off('click', selectPeriod) }
  }, [periods, nature, actions])

  return <section className="freebill-trend-panel" aria-label="收支趋势">
    <header className="freebill-trend-header">
      <div className="freebill-trend-heading">
        <h2>收支趋势</h2>
        <span>{periods.length} {FREEBILL_TREND_UNIT_LABELS[granularity]}</span>
      </div>
      <div className="freebill-trend-controls">
        <select aria-label="账单性质" value={nature} onChange={event => actions.changeNature(event.target.value as FreebillStandardNature)}>
          {FREEBILL_TREND_NATURES.map(value => <option key={value}>{value}</option>)}
        </select>
        <div className="freebill-trend-granularity" role="group" aria-label="趋势粒度">
          {FREEBILL_TREND_GRANULARITIES.map(({ value, label }) => <button key={value} type="button"
            aria-pressed={granularity === value} onClick={() => actions.changeGranularity(value)}>{label}</button>)}
        </div>
      </div>
    </header>
    {hasPeriods ? <div className="freebill-trend-scroll">
      <div className="freebill-trend-chart" ref={chartHost} style={{ width: Math.max(360, 66 + periods.length * 44) }}
        title="点击柱形查看明细；Ctrl+滚轮缩放时间范围" />
    </div> : <p className="freebill-trend-empty">暂无趋势数据</p>}
  </section>
}
