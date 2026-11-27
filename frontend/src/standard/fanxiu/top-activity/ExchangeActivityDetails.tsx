import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import {
  collectFanxiuExchangeActivity, getFanxiuExchangeActivityRankings, getFanxiuExchangeActivitySnapshot,
  type FanxiuExchangeActivityDetail, type FanxiuExchangeActivitySnapshot, type FanxiuExchangeRankingPage,
} from '@/api/fanxiu/activities'
import type { AccountSession } from '@/features/account/accountSession'
import { ActivityToolbar } from '../components/ActivityToolbar'
import { canEditFanxiuActivity, isActivityCollectibleToday, shouldAutoCollectActivity } from '../components/activityStatus'
import { rankingError } from '../schedule/rankingError'
import { RankingResults } from '../schedule/RankingResults'
import { ExchangeShop } from './ExchangeShop'
import './exchangeActivity.css'

const pageSize = 20
const plane = { scope: 'plane', title: '位面排名', subjectLabel: '位面', emptyText: '尚未加载位面榜运行态数据' }
const team = { scope: 'team', title: '团队排名', subjectLabel: '团队', emptyText: '尚未加载团队榜运行态数据' }
const alliance = { ...plane, scope: 'alliance', title: '宗门/位面排名', subjectLabel: '宗门/位面' }

async function readRankings(type: string, id: string, page: number, scope: string) {
  const [personal, comparative] = await Promise.all([
    getFanxiuExchangeActivityRankings(type, id, page, pageSize, 'personal'),
    getFanxiuExchangeActivityRankings(type, id, 1, 100, scope),
  ])
  return { personal, comparative }
}

type Rankings = { personal: FanxiuExchangeRankingPage; comparative: FanxiuExchangeRankingPage }
type Notice = { kind: 'error' | 'success'; text: string }
type CollectionRefresh = { showFeedback: boolean }

export function ExchangeActivityDetails({ account, generation, type, label, initialSnapshot }: {
  account: AccountSession
  generation: number
  type: string
  label: string
  initialSnapshot: FanxiuExchangeActivitySnapshot | null
}) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [snapshot, setSnapshot] = useState(initialSnapshot)
  const [requested, setRequested] = useState<{ id: string }>()
  const [loaded, setLoaded] = useState<typeof requested | null>(initialSnapshot ? undefined : null)
  const [page, setPage] = useState(1)
  const [rankings, setRankings] = useState<Rankings | null>(null)
  const [rankedActivityId, setRankedActivityId] = useState('')
  const [collecting, setCollecting] = useState(false)
  const [refresh, setRefresh] = useState<CollectionRefresh>()
  const [notice, setNotice] = useState<Notice | null>(null)
  const active = useRef(false)
  const collectionPending = useRef(false)
  const completedRefresh = useRef<CollectionRefresh>(undefined)
  const autoChecked = useRef(false)
  const comparison = type === 'beast-abyss' ? team : type === 'tiandi-yiju' ? alliance : plane
  const activity = snapshot?.selected_activity ?? null
  const activityId = activity?.id
  const loadingSnapshot = loaded !== requested
  const canCollect = canEditFanxiuActivity(user) && isActivityCollectibleToday(activity)

  useLayoutEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  useEffect(() => {
    if (initialSnapshot && !requested) return
    let stale = false
    void getFanxiuExchangeActivitySnapshot(type, requested?.id).then(result => {
      if (!stale) setSnapshot(result)
    }).catch(error => {
      if (!stale) setNotice({ kind: 'error', text: rankingError(error, `读取${label}数据失败`) })
    }).finally(() => {
      if (!stale) setLoaded(requested)
    })
    return () => { stale = true }
  }, [initialSnapshot, type, label, requested])

  useEffect(() => {
    if (!activityId || loadingSnapshot) return
    let stale = false
    void readRankings(type, activityId, page, comparison.scope).then(result => {
      if (stale) return
      setRankings(result)
      if (refresh?.showFeedback && refresh !== completedRefresh.current) {
        setNotice({ kind: 'success', text: '已从游戏更新' })
      }
    }).catch(error => {
      if (!stale) setNotice({ kind: 'error', text: rankingError(error, `读取${label}榜单失败`) })
    }).finally(() => {
      if (stale) return
      setRankedActivityId(activityId)
      if (refresh && refresh !== completedRefresh.current) {
        completedRefresh.current = refresh
        collectionPending.current = false
        setCollecting(false)
      }
    })
    return () => { stale = true }
  }, [activityId, loadingSnapshot, type, page, comparison.scope, label, refresh])

  useEffect(() => {
    if (!notice) return
    const timeout = window.setTimeout(() => setNotice(null), 3000)
    return () => window.clearTimeout(timeout)
  }, [notice])

  async function collect(currentActivity: FanxiuExchangeActivityDetail, showFeedback: boolean) {
    if (!active.current || collectionPending.current || account.getGeneration() !== generation ||
      !canEditFanxiuActivity(account.getSnapshot().user) || !isActivityCollectibleToday(currentActivity)) return
    collectionPending.current = true
    setCollecting(true)
    if (showFeedback) setNotice(null)
    try {
      const result = await collectFanxiuExchangeActivity(type, currentActivity.id)
      if (!active.current || account.getGeneration() !== generation) return
      setSnapshot(previous => previous?.selected_activity?.id === currentActivity.id
        ? { ...previous, selected_activity: result } : previous)
      setRefresh({ showFeedback })
    } catch (error) {
      collectionPending.current = false
      if (showFeedback && active.current && account.getGeneration() === generation) {
        setNotice({ kind: 'error', text: rankingError(error, '从游戏更新失败') })
      }
      if (active.current && account.getGeneration() === generation) setCollecting(false)
    }
  }

  useEffect(() => {
    if (autoChecked.current || loadingSnapshot || (activity && rankedActivityId !== activityId)) return
    autoChecked.current = true
    if (activity && canCollect && shouldAutoCollectActivity(activity)) void collect(activity, false)
  })

  return <div className="fanxiu-exchange-details" aria-busy={loadingSnapshot}>
    <ActivityToolbar activities={snapshot?.activities ?? []}
      value={loadingSnapshot ? requested?.id ?? activityId ?? '' : activityId ?? ''}
      onSelect={id => setRequested({ id })}
      collection={canCollect && activity ? { pending: collecting, disabled: loadingSnapshot,
        onCollect: () => { void collect(activity, true) } } : undefined} />
    {notice && <div className={`exchange-notice ${notice.kind}`} role={notice.kind === 'error' ? 'alert' : 'status'}>
      {notice.text}
    </div>}
    {activity ? <>
      <ExchangeShop activity={activity} />
      <RankingResults rows={rankings?.personal.items ?? []} capturedAt={rankings?.personal.last_captured_at}
        planeRows={rankings?.comparative.items ?? []} planeCapturedAt={rankings?.comparative.last_captured_at}
        rewardRatioLabel="丹均积分" comparative={comparison}
        pagination={{ page, pageSize, total: rankings?.personal.total ?? 0, onPageChange: setPage }} />
    </> : !loadingSnapshot && <div className="exchange-empty">暂无{label}活动数据</div>}
    {loadingSnapshot && <div className="exchange-loading" role="status" aria-label="正在读取活动">
      <span className="fanxiu-activity-spinner" aria-hidden="true" />
    </div>}
  </div>
}
