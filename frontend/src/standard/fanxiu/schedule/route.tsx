import React, { useEffect, useState } from 'react'
import { getFanxiuScheduleRankings, type FanxiuScheduleRankingSnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { isResourceActivityType, ResourceRankingPanel } from '../resource-ranking/ResourceRankingPanel'
import { defaultGameplayActivity, isGameplayActivityType, TopActivityPanel } from '../top-activity/TopActivityPanel'
import { rankingError } from './rankingError'
import './schedule.css'

export default function ScheduleRoute({ route, navigation, account }: ReactRouteServices) {
  const [schedule, setSchedule] = useState<FanxiuScheduleRankingSnapshot | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let stale = false
    void getFanxiuScheduleRankings().then(schedule => {
      if (!stale) setSchedule(schedule)
    }).catch(error => {
      if (!stale) setError(rankingError(error, '读取日程失败'))
    })
    return () => { stale = true }
  }, [])

  const { gameplay, resource, activity } = route.query
  const storedGameplay = schedule?.gameplay_rank.activity_type
  const storedResource = schedule?.resource_rank.activity_type
  const gameplayType = [gameplay, activity, storedGameplay].find(isGameplayActivityType) ?? defaultGameplayActivity
  const resourceType = [resource, activity, storedResource].find(isResourceActivityType) ?? null
  const loading = !schedule && !error

  function select(group: 'gameplay' | 'resource', value: string) {
    navigation.replace(compatibilityHref({ ...route, query: { ...route.query, [group]: value } }))
  }

  return <main className="schedule-page" aria-busy={loading}>
    <h2>日程</h2>
    {loading && <p role="status">正在读取日程…</p>}
    {error && <p className="schedule-error" role="alert">{error}</p>}
    {schedule && <>
      <TopActivityPanel account={account} selected={gameplayType} onSelect={value => select('gameplay', value)}
        snapshot={gameplayType === storedGameplay ? schedule.gameplay_rank.snapshot ?? null : null} />
      <ResourceRankingPanel account={account} selected={resourceType} onSelect={value => select('resource', value)}
        snapshot={resourceType === storedResource ? schedule.resource_rank.snapshot ?? null : null} />
    </>}
  </main>
}
