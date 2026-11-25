import React, { useEffect, useState } from 'react'
import {
  getFanxiuExchangeActivitySnapshot, type FanxiuExchangeActivitySnapshot, type FanxiuExchangeRankingItem,
} from '@/api/fanxiu/activities'
import { rankingError } from './rankingError'
import { RankingResults } from './RankingResults'

const extraRewards = [
  { itemId: '52', label: '天衍古髓' },
  { itemId: '9070096', label: '巅峰神识丹' },
]

export function PeakraceTotal({ snapshot }: { snapshot: FanxiuExchangeActivitySnapshot | null }) {
  const [loaded, setLoaded] = useState<FanxiuExchangeActivitySnapshot | null>(null)
  const [error, setError] = useState('')
  const activity = (snapshot ?? loaded)?.selected_activity
  const total = activity?.instance_data.peakrace_total as { key_points?: FanxiuExchangeRankingItem[] } | undefined

  useEffect(() => {
    if (snapshot) return
    let stale = false
    void getFanxiuExchangeActivitySnapshot('peakrace').then(snapshot => {
      if (!stale) setLoaded(snapshot)
    }).catch(error => {
      if (!stale) setError(rankingError(error, '读取天道巅峰失败'))
    })
    return () => { stale = true }
  }, [snapshot])

  return <article className="schedule-stored-ranking">
    {activity && <p>{activity.label}</p>}
    {error && <p role="alert">{error}</p>}
    <RankingResults rows={total?.key_points ?? []} capturedAt={activity?.captured_at} loading={!snapshot && !loaded && !error}
      extraRewardColumns={extraRewards} rewardRatioLabel="丹均积分" />
  </article>
}
