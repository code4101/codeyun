import { init, type ECharts } from 'echarts/core'
import React, { useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  buildBatchChartData, buildBatchChartOption, buildBatchTooltipDetail, type BatchChartDataItem,
} from './batchProfileOptions'
import { formatCompactQuantity, formatSmartMoneyNumber } from './batchProfileFormat'
import type { BatchProfileModel } from './batchProfileModel'
import './batchProfileChart.css'

export function BatchProfileChart({ profile }: { profile: BatchProfileModel }) {
  return <BatchProfileContent key={profile.key} profile={profile} />
}

function BatchProfileContent({ profile }: { profile: BatchProfileModel }) {
  const containerRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<ECharts | null>(null)
  const [selectedKey, setSelectedKey] = useState('')
  const items = useMemo(() => buildBatchChartData(profile), [profile])
  const selectedItem = items.find((item) => item.id === selectedKey)
  const detail = selectedItem ? buildBatchTooltipDetail(selectedItem, profile) : null

  if (selectedKey && !selectedItem) setSelectedKey('')

  useLayoutEffect(() => {
    const container = containerRef.current
    if (!container) return
    const chart = init(container)
    chartRef.current = chart
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(container)
    chart.on('click', ({ data }) => {
      const item = data as BatchChartDataItem | undefined
      if (item?.payload && item.payload.kind !== 'current') setSelectedKey(item.id)
    })
    chart.getZr().on('click', (event) => {
      if (!event.target) setSelectedKey('')
    })
    return () => {
      observer.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useLayoutEffect(() => {
    chartRef.current?.setOption(buildBatchChartOption(profile, items), true)
  }, [profile, items])

  useLayoutEffect(() => {
    const data = items.map((item) => {
      if (item !== selectedItem) return item
      const value: BatchChartDataItem['value'] = [...item.value]
      value[5] = 1
      return { ...item, value }
    })
    chartRef.current?.setOption({ series: [{ name: '批次剖面', data }] })
  }, [items, selectedItem])

  return (
    <div className="batch-profile-body">
      <div className="batch-chart-wrap">
        <div ref={containerRef} className="batch-chart" aria-label={`${profile.name} 批次剖面`} />
      </div>
      <div className="batch-profile-side">
        <div className="batch-pinned-tooltip">
          {detail ? (
            <>
              <div className="batch-pinned-tooltip-title">
                <strong>{detail.title}</strong>
                <button type="button" aria-label="清空批次详情" onClick={() => setSelectedKey('')}>×</button>
              </div>
              {detail.lines.map((line) => (
                <div key={line.label} className="batch-pinned-tooltip-line">
                  <span>{line.label}</span>
                  <strong className={line.tone}>{line.value}</strong>
                </div>
              ))}
            </>
          ) : (
            <div className="batch-detail-empty">
              <strong>批次明细</strong>
              <span>点击图中柱段查看详情</span>
            </div>
          )}
        </div>
        <div className="batch-profile-stats">
          <div><span>原始批次数量</span><strong>{formatCompactQuantity(profile.totalOriginalQty)}</strong></div>
          <div><span>当前剩余</span><strong>{formatCompactQuantity(profile.totalRemainingQty)}</strong></div>
          <div><span>已匹配卖出</span><strong>{formatCompactQuantity(profile.totalSoldQty)}</strong></div>
          <div>
            <span>归因盈亏</span>
            <strong className={profile.realizedPnl < 0 ? 'negative' : undefined}>{formatSmartMoneyNumber(profile.realizedPnl) || '--'}</strong>
          </div>
        </div>
      </div>
    </div>
  )
}
