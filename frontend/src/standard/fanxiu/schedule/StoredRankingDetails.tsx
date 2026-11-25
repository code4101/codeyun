import React, { useEffect, useState } from 'react'
import {
  getFanxiuExchangeActivityRankings, getFanxiuExchangeActivitySnapshot,
  type FanxiuExchangeActivitySnapshot, type FanxiuExchangeRankingPage,
} from '@/api/fanxiu/activities'
import { rankingError } from './rankingError'
import { RankingResults } from './RankingResults'

const pageSize = 20
const activities = {
  'shengxian-hui': { label: '升仙会', finalBoard: true },
  'xiling-zhengwu': { label: '洗灵证武', finalBoard: false },
}
type ActivityType = keyof typeof activities
type Rankings = { personal: FanxiuExchangeRankingPage; plane?: FanxiuExchangeRankingPage }

function StoredRankingResults({ type, activityId }: { type: ActivityType; activityId: string }) {
  const [page, setPage] = useState(1)
  const [data, setData] = useState<Rankings | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const finalBoard = activities[type].finalBoard

  useEffect(() => {
    let stale = false
    setLoading(true)
    setError('')
    const personal = getFanxiuExchangeActivityRankings(type, activityId, page, pageSize, 'personal')
    const plane = finalBoard ? undefined : getFanxiuExchangeActivityRankings(type, activityId, 1, 100, 'plane')
    void Promise.all([personal, plane]).then(([personal, plane]) => {
      if (!stale) setData({ personal, plane })
    }).catch(error => {
      if (!stale) setError(rankingError(error, finalBoard ? '读取巅峰榜失败' : '读取榜单失败'))
    }).finally(() => {
      if (!stale) setLoading(false)
    })
    return () => { stale = true }
  }, [type, activityId, page, finalBoard])

  const personal = data?.personal
  const total = (finalBoard ? personal?.entry_total : personal?.total) ?? 0
  return <>
    {error && <p role="alert">{error}</p>}
    {!error && !finalBoard && personal && !personal.loaded_entry_count && <p>活动已入库；实时名次尚未采集，以下显示已知奖励档次。</p>}
    <RankingResults rows={(finalBoard ? personal?.entries : personal?.items) ?? []}
      capturedAt={personal?.last_captured_at} loading={loading} hideRewards={finalBoard}
      planeRows={finalBoard ? undefined : data?.plane?.items ?? []} planeCapturedAt={data?.plane?.last_captured_at}
      emptyText={finalBoard ? '本期最终巅峰榜尚未采集' : undefined}
      pagination={{ page, pageSize, total, onPageChange: setPage }} />
  </>
}

export function StoredRankingDetails({ type, initialSnapshot }: {
  type: ActivityType
  initialSnapshot: FanxiuExchangeActivitySnapshot | null
}) {
  const [loaded, setLoaded] = useState<FanxiuExchangeActivitySnapshot | null>(null)
  const [selection, setSelection] = useState<string | null>(null)
  const [error, setError] = useState('')
  const { label, finalBoard } = activities[type]
  const snapshot = initialSnapshot ?? loaded
  const selectedId = selection ?? snapshot?.selected_activity?.id ?? snapshot?.activities[0]?.id ?? ''

  useEffect(() => {
    if (initialSnapshot) return
    let stale = false
    void getFanxiuExchangeActivitySnapshot(type).then(snapshot => {
      if (!stale) setLoaded(snapshot)
    }).catch(error => {
      if (!stale) setError(rankingError(error, `读取${label}活动失败`))
    })
    return () => { stale = true }
  }, [type, initialSnapshot, label])

  return <div className="schedule-stored-ranking" aria-busy={!snapshot && !error}>
    <select aria-label={`选择${label}活动`} value={selectedId} disabled={!snapshot?.activities.length}
      onChange={event => setSelection(event.target.value)}>
      {!snapshot?.activities.length && <option value="">暂无活动数据</option>}
      {snapshot?.activities.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
    </select>
    {finalBoard && <p>最终巅峰榜 · 活动结束当晚采集</p>}
    {error && <p role="alert">{error}</p>}
    {!snapshot && !error && <p role="status">正在读取活动…</p>}
    {selectedId && <StoredRankingResults key={selectedId} type={type} activityId={selectedId} />}
  </div>
}
