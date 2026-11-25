import React, { useEffect, useState } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { AXIS_END, AXIS_START, AXIS_Y, BOARD_CENTER, PIXELS_PER_HOUR, chartViewBox, clocks, dateBands, ticks } from './clockModel'
import './worldClock.css'

export function WorldClock() {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>
    const schedule = () => {
      timer = setTimeout(() => { setNow(new Date()); schedule() }, 60_000 - Date.now() % 60_000)
    }
    schedule()
    return () => clearTimeout(timer)
  }, [])
  const points = clocks(now)
  return <section className="world-clock" aria-labelledby="world-clock-heading">
    <header className="page-header"><div><h2 id="world-clock-heading">时区时间</h2>
      <p className="subtitle">以北京时间为中心，查看各地当地时间。</p></div>
      <div className="live-indicator"><span className="live-dot" /> 实时更新</div></header>
    <section className="timeline-section" aria-label="各地时间与北京时差">
      <CatalogViewport className="timeline-viewport" label="时区时间图，窄屏可横向滚动">
        <svg className="timeline-chart" width="100%" viewBox={chartViewBox} role="img"
          aria-label="以北京时间为基准，上方显示地点和 UTC 偏移，下方显示当地时间和日期" style={{ display: 'block', fontFamily: 'system-ui, sans-serif' }}>
          <rect x="0" y="0" width="1320" height="180" fill="#ffffff" />
          <text x={AXIS_START} y="15" fill="#8495aa" fontSize="11">← 比北京早</text>
          <text x={AXIS_END} y="15" fill="#8495aa" fontSize="11" textAnchor="end">比北京晚 →</text>
          {points.map(clock => <line key={clock.id} x1={clock.x} x2={clock.x} y1="62" y2="105"
            stroke={clock.id === 'beijing' ? '#3f7fc5' : '#b4c4d7'} strokeWidth={1.2} />)}
          <line x1={AXIS_START} x2={AXIS_END} y1={AXIS_Y} y2={AXIS_Y} stroke="#5a83b7" strokeWidth={3} strokeLinecap="round" />
          {ticks.map(tick => <line key={tick} x1={BOARD_CENTER + tick * PIXELS_PER_HOUR} x2={BOARD_CENTER + tick * PIXELS_PER_HOUR}
            y1={AXIS_Y - 6} y2={AXIS_Y + 6} stroke="#5a83b7" strokeWidth={2} />)}
          {dateBands(now).map((band, index) => <g key={band.label}>
            <rect x={band.x} y="146" width={band.width} height="24" fill={index % 2 ? '#eaf2fb' : '#f3f7fc'} />
            {index > 0 && <line x1={band.x} x2={band.x} y1="146" y2="170" stroke="#cb9658" strokeWidth={1.5} />}
            <text x={band.x + band.width / 2} y="163" textAnchor="middle" fill="#4f6887" fontSize={11} fontWeight={600}>{band.label}</text>
          </g>)}
          {points.map(clock => {
            const beijing = clock.id === 'beijing'
            return <g key={clock.id}>
              <title>{`${clock.name}（${clock.region}）：${clock.time}`}</title>
              <circle cx={clock.x} cy={AXIS_Y} r={beijing ? 6 : 4} fill={beijing ? '#247bd2' : '#496e98'} stroke="#ffffff" strokeWidth={1.5} />
              <text x={clock.x} y="40" textAnchor="middle" fill={beijing ? '#2365b5' : '#263e5a'} fontSize={clock.compact ? 11 : 12} fontWeight={600}>{clock.name}</text>
              <text x={clock.x} y="56" textAnchor="middle" fill="#8695a8" fontSize={clock.compact ? 9 : 10}>{clock.utcLabel}</text>
              <text x={clock.x} y="122" textAnchor="middle" fill={beijing ? '#2365b5' : '#344b67'}
                fontSize={clock.compact ? 11 : 13} fontWeight={600} style={{ fontVariantNumeric: 'tabular-nums' }}>{clock.time}</text>
            </g>
          })}
        </svg>
      </CatalogViewport>
      <div className="axis-footer"><span>横轴按实际时差定位</span><span>伦敦和美国城市的夏令时自动调整</span></div>
    </section>
    <p className="footnote">贝克岛为无人岛，用于标示 UTC−12 端点。有常住人口的最晚时区为 UTC−11（如美属萨摩亚）。时间以当前设备时钟为准。</p>
  </section>
}
