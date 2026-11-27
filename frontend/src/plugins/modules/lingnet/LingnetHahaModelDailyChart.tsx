import React, { useLayoutEffect, useRef } from 'react'
import { init, use, type ECharts } from 'echarts/core'
import { BarChart, LineChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { hahaDailyOptions } from '@lingnet/quota/hahaDailyOptions'
import type { HahaModelDay, HahaModelUsageResponse } from '@lingnet/quota/types'

use([BarChart, LineChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])

export default function LingnetHahaModelDailyChart({ days, codehubErrors }: {
  days: HahaModelDay[]; codehubErrors: NonNullable<HahaModelUsageResponse['codehub_errors']>
}) {
  const host = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  useLayoutEffect(() => {
    const node = host.current
    if (!node) return
    const instance = init(node)
    chart.current = instance
    const resize = new ResizeObserver(() => instance.resize())
    resize.observe(node)
    return () => { resize.disconnect(); instance.dispose(); chart.current = null }
  }, [])
  useLayoutEffect(() => { chart.current?.setOption(hahaDailyOptions(days, codehubErrors), true) }, [days, codehubErrors])
  return <>
    <div ref={host} className="lingnet-quota-daily" role="img" aria-label="最近14天每日消耗堆叠柱图与CC错误总数折线图" />
    <p className="lingnet-quota-daily-note">最近 14 天 · 左轴消耗（美元），今日持续累计 · 右轴错误（次），每天 00:00 更新昨日 · 未采集日期留空</p>
    <p className="lingnet-quota-daily-note">CC 错误包含网页 SDK、CLI 及子 agent 的已记录错误和重试；CLI 未记录的重试无法补算</p>
  </>
}
