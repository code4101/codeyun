import React, { useLayoutEffect, useRef } from 'react'
import { init, use, type ECharts } from 'echarts/core'
import { BarChart, CustomChart, LineChart } from 'echarts/charts'
import { DataZoomComponent, GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { historyOption, intradayOption } from './marketChartOptions'
import type { Period } from './tradeModel'
import type { MarketChartData } from './useMarketChart'

use([BarChart, CustomChart, LineChart, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

export default function MarketChart({ data, period, label }: { data: MarketChartData; period: Period; label: string }) {
  const node = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  useLayoutEffect(() => {
    const element = node.current
    if (!element) return
    const instance = init(element)
    chart.current = instance
    const resize = new ResizeObserver(() => instance.resize())
    resize.observe(element)
    return () => {
      resize.disconnect()
      instance.dispose()
      chart.current = null
    }
  }, [])
  useLayoutEffect(() => {
    chart.current?.setOption(data.kind === 'intraday' ? intradayOption(data.rows, period) : historyOption(data.rows, period), true)
  }, [data, period])

  return <div ref={node} className="trade-workbench-chart" role="img" aria-label={label} />
}
