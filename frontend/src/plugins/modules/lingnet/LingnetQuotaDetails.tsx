import React, { lazy, Suspense, useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetApi } from '@lingnet/apiClient'
import { readQuota } from '@lingnet/quota/cache'
import { quotaView } from '@lingnet/quota/view'
import { quotaTitle } from '@lingnet/quota/summary'
import { compareRingPace } from '@lingnet/quota/chartPaces'
import type { ProviderQuotaSnapshot } from '@lingnet/quota/types'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'

const QuotaLineChart = lazy(() => import('@/standard/ai/reset-codex/QuotaLineChart'))
const HahaModelDailyChart = lazy(() => import('./LingnetHahaModelDailyChart'))
type QuotaSource = Pick<LingnetApi, 'resourceQuota'>
type QuotaProps = { api: QuotaSource; signal: AbortSignal; resource: string; label: string }
const emptyView = { percent: null, chart: null, readings: [], periodLabel: '' }

function useQuota(api: QuotaSource, signal: AbortSignal, resource: string, poll = false) {
  const [record, setRecord] = useState<{ resource: string; snapshot?: ProviderQuotaSnapshot; failure?: string }>()
  useEffect(() => {
    if (!resource || signal.aborted) return
    let current = true
    function refresh() {
      void readQuota(api, resource).then(snapshot => {
        if (current && !signal.aborted) setRecord({ resource, snapshot })
      }, error => {
        if (current && !signal.aborted) {
          setRecord(previous => ({ resource, snapshot: previous?.resource === resource ? previous.snapshot : undefined, failure: errorMessage(error) }))
        }
      })
    }
    refresh()
    const timer = poll ? window.setInterval(() => { if (!document.hidden) refresh() }, 60_000) : undefined
    return () => { current = false; window.clearInterval(timer) }
  }, [api, signal, resource, poll])
  const result = record?.resource === resource ? record : undefined
  const snapshot = result?.snapshot
  return {
    snapshot,
    issue: result?.failure || snapshot?.error || snapshot?.data.error || (snapshot?.stale ? '历史快照' : ''),
    view: snapshot ? quotaView(snapshot) : emptyView,
    loading: !result,
  }
}

function QuotaHintButton({ className, text, label, light, onClick, children }: {
  className: string; text: string; label: string; light?: boolean; onClick?: () => void; children: ReactNode
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const timer = useRef<number>(undefined)
  const [open, setOpen] = useState(false)
  useConversationPopover(open, anchor, surface, 'top', arrow)
  useEffect(() => () => window.clearTimeout(timer.current), [])
  function hover(visible: boolean) {
    window.clearTimeout(timer.current)
    if (visible) timer.current = window.setTimeout(() => setOpen(true), light ? 300 : 150)
    else setOpen(false)
  }
  return <>
    <button ref={anchor} type="button" className={className} aria-label={label} aria-describedby={open ? id : undefined}
      onPointerEnter={event => { if (event.pointerType !== 'touch') hover(true) }}
      onPointerLeave={() => hover(false)} onFocus={() => hover(true)} onBlur={() => hover(false)}
      onClick={() => { if (onClick) { hover(false); onClick() } else { window.clearTimeout(timer.current); setOpen(!open) } }}>
      {children}
    </button>
    {open && createPortal(<div ref={surface} id={id} className={`lingnet-composer-popover lingnet-quota-hint${light ? '' : ' lingnet-context-tip'}`}
      role="tooltip">
      {text.split('\n').map((line, index) => <div key={index}>{line}</div>)}
      <span ref={arrow} className="lingnet-composer-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(anchor.current))}
  </>
}

export function LingnetSupplierQuota({ api, signal, resource, label, onOpen }: QuotaProps & { onOpen(): void }) {
  const { snapshot, view } = useQuota(api, signal, resource)
  const pace = compareRingPace(view.chart, view.percent)
  const title = quotaTitle(view, pace?.theoretical)
  const radius = pace ? 10.5 : 8.5
  const classes = ['lingnet-supplier-ring', view.percent === null ? 'unknown' : view.percent < 10 ? 'low' : view.percent < 30 ? 'warn' : '',
    pace && pace.difference < -.1 ? 'pace-fast' : pace && pace.difference > .1 ? 'pace-slow' : '', snapshot?.stale ? 'stale' : ''].filter(Boolean).join(' ')
  return <QuotaHintButton className="lingnet-supplier-quota" label={`${label} 额度：${title}`} text={title} onClick={onOpen} light>
    <svg viewBox="0 0 24 24" aria-hidden="true" className={classes}>
      {pace && <>
        <circle className="theory-track" cx="12" cy="12" r="7" />
        <circle className="theory-arc" cx="12" cy="12" r="7" pathLength={100} strokeDasharray={`${pace.theoretical} 100`} />
      </>}
      <circle className="track" cx="12" cy="12" r={radius} />
      {view.percent !== null && <circle className="remaining" cx="12" cy="12" r={radius} pathLength={100} strokeDasharray={`${view.percent} 100`} />}
    </svg>
  </QuotaHintButton>
}

export function LingnetQuotaDetails({ api, signal, resource, label }: QuotaProps) {
  const { snapshot, view, issue, loading } = useQuota(api, signal, resource, true)
  const observedAt = snapshot?.data.observed_at
  const observed = observedAt ? new Date(typeof observedAt === 'number' ? observedAt * 1000 : observedAt) : undefined
  const time = observed && Number.isFinite(observed.getTime()) ? observed.toLocaleString('zh-CN', { hour12: false }) : ''
  const hasData = view.readings.length > 0 || !!view.chart
  const daily = snapshot?.provider === 'hahamodel' && (snapshot.data.daily_usage?.length || snapshot.data.codehub_errors?.length)
  return <div className="lingnet-quota-card" aria-busy={loading}>
    <div className="lingnet-quota-head">
      <strong title={time ? `采集于 ${time}` : undefined}>{label}</strong>
      {issue && <QuotaHintButton className={`lingnet-quota-status ${hasData ? 'warning' : 'error'}`} text={issue} label={issue}><span /></QuotaHintButton>}
    </div>
    {view.readings.map(row => <div className="lingnet-quota-reading" key={row.label}><span>{row.label}</span><strong>{row.text}</strong></div>)}
    {view.chart ? <Suspense fallback={null}><QuotaLineChart data={view.chart} label={`${label}额度趋势`} /></Suspense>
      : daily ? <Suspense fallback={null}>
        <HahaModelDailyChart days={snapshot.data.daily_usage ?? []} codehubErrors={snapshot.data.codehub_errors ?? []} />
      </Suspense> : !view.readings.length && !loading && (!issue || !!snapshot?.stale && !snapshot?.error && !snapshot.data.error)
        ? <p className="lingnet-quota-note">暂无额度数据</p> : null}
  </div>
}
