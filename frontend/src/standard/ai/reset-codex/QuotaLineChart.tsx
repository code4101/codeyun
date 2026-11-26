import React, { useLayoutEffect, useRef } from 'react'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, ScatterChart } from 'echarts/charts'
import { GridComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { LineChartData } from './chartTypes'
import { quotaChartOptions } from './quotaChartOptions'

use([LineChart, ScatterChart, GridComponent, TooltipComponent, MarkLineComponent, CanvasRenderer])

export default function QuotaLineChart({ data, label }: { data: LineChartData; label: string }) {
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)

  useLayoutEffect(() => {
    const node = host.current
    if (!node) return
    const instance = init(node)
    chart.current = instance
    const resize = new ResizeObserver(() => instance.resize())
    resize.observe(node)
    return () => {
      resize.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])
  useLayoutEffect(() => {
    chart.current?.setOption(quotaChartOptions(data) ?? { series: [] }, true)
  }, [data])

  const paces = new Map<string, string>()
  for (const pace of data.paces ?? []) {
    if (!paces.has(pace.label)) paces.set(pace.label, pace.color ?? '#94a3b8')
  }
  function legend(text: string, color: string, dashed = false) {
    return <span key={text}><i className={dashed ? 'codex-quota-pace' : undefined} style={{ borderColor: color }} />{text}</span>
  }
  return <div className="codex-quota-chart">
    <div ref={host} className="codex-quota-plot" role="img" aria-label={label} />
    {(data.actualLabel || paces.size > 0) && <div className="codex-quota-legend">
      {data.actualLabel && legend(data.actualLabel, '#22c55e')}
      {paces.size > 0 && <span className="codex-quota-legend-prefix">剩余→重置：</span>}
      {[...paces].map(([text, color]) => legend(text, color, true))}
    </div>}
  </div>
}
