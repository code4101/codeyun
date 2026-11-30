import React, { useLayoutEffect, useRef } from 'react'
import { init, use, type ECharts } from 'echarts/core'
import { LineChart, ScatterChart } from 'echarts/charts'
import { GridComponent, MarkLineComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import type { LineChartData } from './chartTypes'
import { formatClock, quotaChartOptions } from './quotaChartOptions'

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

  return <div className="codex-quota-chart">
    <div ref={host} className="codex-quota-plot" role="img" aria-label={label} />
    {data.resetAt && <div className="codex-quota-reset">重置 {formatClock(data.resetAt)}</div>}
  </div>
}
