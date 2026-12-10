import React, { useEffect, useMemo, useState, useId, useRef } from 'react'
import type { CodexWorkloadResponse } from '@/api/codexSessions'
import type { AccountSession } from '@/features/account/accountSession'
import { useHoverIntent } from '@/components/overlay/useHoverIntent'
import type { HistoryColors } from './historyColors'
import type { HistorySource } from './historyIndex'
import { extractErrorMessage } from './historyMessageModel'
import {
  projectWorkload, resolveWorkloadDates, workloadBounds, WORKLOAD_CHART_PADDING, WORKLOAD_GRANULARITY_OPTIONS, WORKLOAD_METRIC_OPTIONS,
  type CodexWorkloadChartModel, type CodexWorkloadGranularity, type CodexWorkloadMetric, type WorkloadBounds, type WorkloadDateRange,
} from './historyWorkloadModel'
import { readHistoryWorkload } from './historyWorkloadSource'
import { WorkloadDateRangePicker } from './WorkloadDateRangePicker'

export interface HistoryWorkloadProps {
  account: AccountSession
  source: HistorySource | null
  refresh: number
  colors: HistoryColors
}

interface WorkloadState {
  data: CodexWorkloadResponse | null
  bounds: WorkloadBounds | null
  dates: WorkloadDateRange
  error: string
  loading: boolean
}

export default function HistoryWorkload(props: HistoryWorkloadProps) {
  const { source } = props
  const key = source && JSON.stringify([source.entryId, source.rootDir, source.devices.map(device => device.id)])
  return <WorkloadPanel key={key} {...props} />
}

function WorkloadPanel({ account, source, refresh, colors }: HistoryWorkloadProps) {
  const [state, setState] = useState<WorkloadState>({ data: null, bounds: null, dates: null, error: '', loading: false })
  const [granularity, setGranularity] = useState<CodexWorkloadGranularity>('day')
  const [metric, setMetric] = useState<CodexWorkloadMetric>('duration')
  const { data, bounds, dates, error, loading } = state

  useEffect(() => {
    if (!source) return
    const request = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (account.getGeneration() !== generation) request.abort() })
    setState(previous => ({ ...previous, error: '', loading: true }))
    void readHistoryWorkload(source, request.signal).then(data => {
      if (request.signal.aborted) return
      const bounds = workloadBounds(data)
      setState(previous => ({ data, bounds, dates: resolveWorkloadDates(previous.dates, bounds), error: '', loading: false }))
    }).catch(reason => {
      if (request.signal.aborted) return
      setState({ data: null, bounds: null, dates: null, error: extractErrorMessage(reason, '读取 Codex 工作强度失败'), loading: false })
    })
    return () => { stop(); request.abort() }
  }, [account, source, refresh])

  const projection = useMemo(() => projectWorkload(data, bounds, dates, granularity, metric, colors.project),
    [data, bounds, dates, granularity, metric, colors])
  const { chart, description, threads, primary, secondary } = projection
  const helpTip = useRef<HTMLSpanElement>(null)
  const { open: help, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 120, closeDelay: 220, overlayRef: helpTip })
  const helpId = useId()
  return <section className="codex-workload-panel" aria-label="工作统计" aria-busy={loading}>
    <div className="codex-workload-header">
      <div className="codex-workload-title-group">
        <div className="codex-workload-title-row">
          <span className="codex-workload-title">工作统计</span>
          <span className={`codex-workload-help${help ? ' is-open' : ''}`}>
            <button type="button" className="codex-help-button" aria-label="工作统计说明"
              aria-describedby={help ? helpId : undefined} {...triggerHandlers} onFocus={openNow} onBlur={closeNow}
              onClick={() => { if (help) closeNow(); else openNow() }} onKeyDown={event => {
                if (event.key === 'Escape') { closeNow(); event.currentTarget.blur() }
              }}><span aria-hidden="true">?</span></button>
            <span ref={helpTip} className="codex-workload-tooltip" id={helpId} role="tooltip" {...overlayHandlers}>{description}</span>
          </span>
        </div>
      </div>
      <div className="codex-workload-header-side">
        <label className="codex-workload-granularity"><small>颗粒度</small>
          <select className="codex-workload-granularity-select" value={granularity} onChange={event => {
            const next = event.target.value as CodexWorkloadGranularity
            setGranularity(next)
            setMetric(previous => WORKLOAD_METRIC_OPTIONS[next].some(option => option.value === previous)
              ? previous : WORKLOAD_METRIC_OPTIONS[next][0]!.value)
          }}>{WORKLOAD_GRANULARITY_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}</select>
        </label>
        <label className="codex-workload-granularity"><small>统计指标</small>
          <select className="codex-workload-granularity-select" value={metric}
            onChange={event => setMetric(event.target.value as CodexWorkloadMetric)}>
            {WORKLOAD_METRIC_OPTIONS[granularity].map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
          </select>
        </label>
        <div className="codex-workload-granularity codex-workload-range">
          <small>统计范围</small>
          <WorkloadDateRangePicker bounds={bounds} value={dates} onChange={next => setState(previous => ({ ...previous, dates: next }))} />
        </div>
        {data && <div className="codex-workload-stats">
          {[primary, secondary, { label: '线程', value: threads }].map(stat => <div key={stat.label} className="codex-workload-stat">
            <small>{stat.label}</small><strong>{stat.value}</strong>
          </div>)}
        </div>}
      </div>
    </div>

    {error ? <div role="alert" className="codex-workload-empty">{error}</div> : data && <>
      {chart?.hasActivity ? <WorkloadChart chart={chart} /> : <div className="codex-workload-empty">当前根目录下还没有可统计的工作区间</div>}
      <div className="codex-workload-footer">{Boolean(data.skipped_threads) && <small>跳过 {data.skipped_threads} 条缺失或异常会话</small>}</div>
    </>}
    {loading && <div className="codex-workload-loading" role="status" aria-label="正在读取工作统计"><span aria-hidden="true" /></div>}
  </section>
}

function WorkloadChart({ chart }: { chart: CodexWorkloadChartModel }) {
  const left = WORKLOAD_CHART_PADDING.left
  const right = chart.chartWidth - WORKLOAD_CHART_PADDING.right
  const base = chart.baselineY
  const clipKey = useId().replace(/[^\w-]/g, '')
  const clipId = (barId: string) => `${clipKey}-${barId}`
  return <div className="codex-workload-chart-shell">
    <svg className="codex-workload-chart" viewBox={chart.viewBox} preserveAspectRatio="none" aria-hidden="true">
      <defs>{chart.bars.map(bar => <clipPath id={clipId(bar.clipId)} key={bar.clipId} clipPathUnits="userSpaceOnUse">
        <rect x={bar.x} y={bar.y} width={bar.width} height={bar.height} rx="4" ry="4" />
      </clipPath>)}</defs>
      <g className="codex-workload-guides">
        {chart.guides.map(guide => <line key={guide.key} x1={left} x2={right} y1={guide.y} y2={guide.y} className="codex-workload-guide-line" />)}
        {chart.guides.map(guide => <text key={`label-${guide.key}`} x={chart.chartWidth - 2} y={guide.y - 4}
          className="codex-workload-guide-text">{guide.label}</text>)}
      </g>
      <line x1={left} x2={right} y1={base} y2={base} className="codex-workload-baseline" />
      <g className="codex-workload-tick-guides">{chart.ticks.map(tick => <React.Fragment key={tick.key}>
        <line x1={tick.x} x2={tick.x} y1={WORKLOAD_CHART_PADDING.top} y2={base} className="codex-workload-tick-guide-line" />
        <line x1={tick.x} x2={tick.x} y1={base} y2={base + 4} className="codex-workload-tick-mark" />
      </React.Fragment>)}</g>
      <g className="codex-workload-bars">{chart.bars.map(bar => <g key={bar.key}>
        <g clipPath={`url(#${clipId(bar.clipId)})`}>{bar.slices.map(slice => <rect key={slice.key}
          x={bar.x} y={slice.y} width={bar.width} height={slice.height} fill={slice.fill} className="codex-workload-bar-slice">
          <title>{slice.title}</title>
        </rect>)}</g>
        <rect x={bar.x} y={bar.y} width={bar.width} height={bar.height} rx="4" ry="4" className="codex-workload-bar-frame"><title>{bar.title}</title></rect>
      </g>)}</g>
      {chart.ticks.map(tick => tick.showLabel !== false && tick.label ? <text key={tick.key} x={tick.x} y={chart.chartHeight - 6}
        textAnchor="middle" className="codex-workload-tick-text">{tick.label}</text> : null)}
    </svg>
  </div>
}
