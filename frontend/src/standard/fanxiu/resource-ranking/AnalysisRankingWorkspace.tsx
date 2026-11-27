import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import {
  getFanxiuExchangeActivitySnapshot, type FanxiuExchangeActivityDetail, type FanxiuExchangeActivitySnapshot,
  type FanxiuExchangeRankingPage,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { ActivityToolbar } from '../components/ActivityToolbar'
import { canEditFanxiuActivity, isActivityCollectibleToday, shouldAutoCollectActivity } from '../components/activityStatus'
import { rankingError } from '../schedule/rankingError'

export interface AnalysisRankings {
  personal?: FanxiuExchangeRankingPage
  plane?: FanxiuExchangeRankingPage
  error?: string
}

interface Updates<Reference, Details> {
  activity?: FanxiuExchangeActivityDetail
  reference?: Reference
  details?: Details
  warning?: string
}

export interface AnalysisRankingSource<Reference, Details extends AnalysisRankings> {
  type: string
  label: string
  referenceLabel: string
  updateMessage: string
  loadReference: () => Promise<Reference>
  loadDetails: (activity: FanxiuExchangeActivityDetail) => Promise<Details>
  collect: (activity: FanxiuExchangeActivityDetail, details: Details | undefined,
    isCurrent: () => boolean) => Promise<Updates<Reference, Details>>
  freshness?: (activity: FanxiuExchangeActivityDetail, reference: Reference | undefined) => readonly (string | undefined)[]
}

export function AnalysisRankingWorkspace<Reference, Details extends AnalysisRankings>({ source, account, generation, children }: {
  source: AnalysisRankingSource<Reference, Details>
  account: AccountSession
  generation: number
  children: (data: { activity: FanxiuExchangeActivityDetail | null; reference: Reference | undefined;
    details: Details | undefined; readingReference: boolean }) => ReactNode
}) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [snapshot, setSnapshot] = useState<FanxiuExchangeActivitySnapshot | null>(null)
  const [reference, setReference] = useState<Reference>()
  const [details, setDetails] = useState<Details>()
  const [requested, setRequested] = useState<{ id: string }>()
  const [pending, setPending] = useState(true)
  const [readingReference, setReadingReference] = useState(true)
  const [collecting, setCollecting] = useState(false)
  const [error, setError] = useState('')
  const [referenceError, setReferenceError] = useState('')
  const [notice, setNotice] = useState<{ text: string; success: boolean } | null>(null)
  const active = useRef(false)
  const initialSettled = useRef(false)
  const collectionPending = useRef(false)
  const activity = snapshot?.selected_activity ?? null
  const canCollect = canEditFanxiuActivity(user) && isActivityCollectibleToday(activity)

  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  useEffect(() => {
    let cancelled = false
    const current = () => !cancelled && account.getGeneration() === generation
    void source.loadReference().then(result => {
      if (current()) setReference(result)
    }).catch(cause => {
      if (current()) setReferenceError(rankingError(cause, `读取${source.referenceLabel}失败`))
    }).finally(() => {
      if (current()) setReadingReference(false)
    })
    return () => { cancelled = true }
  }, [account, generation, source])

  useEffect(() => {
    let cancelled = false
    const current = () => !cancelled && account.getGeneration() === generation
    async function load() {
      let readingSnapshot = true
      try {
        const result = await getFanxiuExchangeActivitySnapshot(source.type, requested?.id)
        if (!current()) return
        setSnapshot(result)
        const selected = result.selected_activity
        if (!selected) {
          setError(`暂无${source.label}活动实例`)
          return
        }
        readingSnapshot = false
        const data = await source.loadDetails(selected)
        if (current()) setDetails(data)
      } catch (cause) {
        if (current()) setError(rankingError(cause, `读取${source.label}${readingSnapshot ? '活动' : '数据'}失败`))
      } finally {
        if (current()) setPending(false)
      }
    }
    void load()
    return () => { cancelled = true }
  }, [account, generation, requested, source])

  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(null), 3000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  async function collect(feedback: boolean) {
    const current = () => active.current && account.getGeneration() === generation
    if (!activity || !current() || collectionPending.current ||
      !canEditFanxiuActivity(account.getSnapshot().user) || !isActivityCollectibleToday(activity)) return
    collectionPending.current = true
    setCollecting(true)
    if (feedback) setNotice(null)
    try {
      const result = await source.collect(activity, details, current)
      if (!current()) return
      if (result.activity) setSnapshot(previous => previous ? { ...previous, selected_activity: result.activity } : previous)
      if (result.reference !== undefined) {
        setReference(result.reference)
        setReferenceError('')
      }
      if (result.details) {
        setDetails(result.details)
        setError('')
      }
      if (feedback) setNotice({ success: !result.warning, text: result.warning ?? source.updateMessage })
    } catch (cause) {
      if (feedback && current()) setNotice({ success: false, text: rankingError(cause, '更新榜单失败') })
    } finally {
      collectionPending.current = false
      if (current()) setCollecting(false)
    }
  }

  useEffect(() => {
    if (pending || readingReference || initialSettled.current) return
    initialSettled.current = true
    if (!requested && canCollect && activity && shouldAutoCollectActivity(activity, source.freshness?.(activity, reference))) {
      void collect(false)
    }
  })

  const loadError = [error, details?.error, referenceError].filter(Boolean).join('；')
  return <>
    <ActivityToolbar activities={snapshot?.activities ?? []} value={(pending && requested?.id) || activity?.id || ''}
      onSelect={id => { setError(''); setDetails(undefined); setPending(true); setRequested({ id }) }}
      collection={canCollect ? { pending: collecting, disabled: pending || readingReference,
        onCollect: () => { void collect(true) } } : undefined} />
    <div className="ranking-content" aria-busy={pending}>
      {loadError && <div className="activity-milestone-warning" role="alert">{loadError}</div>}
      {notice && <div className={`activity-milestone-notice${notice.success ? ' success' : ''}`}
        role={notice.success ? 'status' : 'alert'}>{notice.text}</div>}
      {children({ activity, reference, details, readingReference })}
      {pending && <div className="activity-milestone-loading" role="status" aria-label="正在读取活动">
        <span className="fanxiu-activity-spinner" aria-hidden="true" />
      </div>}
    </div>
  </>
}
