import React, { useEffect, useState, useSyncExternalStore } from 'react'
import type { FanxiuExchangeActivitySnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DANDAO_WENDING_OFFICIAL_NAME } from '../dandao-wending/model'
import { LIANTI_FAXIANG_OFFICIAL_NAME } from '../lianti-faxiang/model'
import { LINGCHONG_JINGWU_OFFICIAL_NAME } from '../lingchong-jingwu/model'
import { PeakraceTotal } from '../schedule/PeakraceTotal'
import { rankingError } from '../schedule/rankingError'
import { RankingPanel } from '../schedule/RankingPanel'
import { StoredRankingDetails } from '../schedule/StoredRankingDetails'
import { MilestoneRankingDetails } from './MilestoneRankingDetails'
import { GroupedRankingDetails } from './GroupedRankingDetails'
import './resourceRanking.css'

const resourceActivities = [
  { label: '洗灵证武', value: 'xiling-zhengwu' },
  { label: '灵装化道', value: 'lingzhuang-huadao' },
  { label: '瑶池花会', value: 'yaochi-flower-festival' },
  { label: '缘定三生', value: 'yuanding-sansheng' },
  { label: LINGCHONG_JINGWU_OFFICIAL_NAME, value: 'lingchong-jingwu' },
  { label: '社团灵宠', value: 'shequn-lingchong' },
  { label: LIANTI_FAXIANG_OFFICIAL_NAME, value: 'lianti-faxiang' },
  { label: DANDAO_WENDING_OFFICIAL_NAME, value: 'dandao-wending' },
  { label: '天道巅峰', value: 'peakrace' },
] as const

export type ResourceActivityType = typeof resourceActivities[number]['value']
export function isResourceActivityType(value: unknown): value is ResourceActivityType {
  return resourceActivities.some(option => option.value === value)
}

const analysisDetails = {
  'lingzhuang-huadao': () => import('../lingzhuang-huadao/RankingDetails'),
  'yaochi-flower-festival': () => import('../yaochi-flower-festival/RankingDetails'),
}

type AnalysisProps = { account: ReactRouteServices['account']; generation: number }
function AnalysisDetails({ activity, ...props }: AnalysisProps & { activity: keyof typeof analysisDetails }) {
  const [Details, setDetails] = useState<React.ComponentType<AnalysisProps> | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    void analysisDetails[activity]().then(module => {
      if (active) setDetails(() => module.default)
    }).catch(cause => {
      if (active) setError(rankingError(cause, '加载活动详情失败'))
    })
    return () => { active = false }
  }, [activity])
  if (error) return <p role="alert">{error}</p>
  return Details ? <Details {...props} /> : <p role="status">正在加载活动详情…</p>
}

function ResourceDetails({ activity, account, generation, snapshot }: {
  activity: ResourceActivityType
  account: ReactRouteServices['account']
  generation: number
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  if (activity === 'peakrace') return <PeakraceTotal snapshot={snapshot} />
  if (activity === 'xiling-zhengwu') return <StoredRankingDetails type={activity} initialSnapshot={snapshot} />
  if (activity === 'shequn-lingchong') return <StoredRankingDetails type={activity} initialSnapshot={null} />
  if (activity === 'lianti-faxiang' || activity === 'dandao-wending') {
    return <MilestoneRankingDetails type={activity} account={account} generation={generation} initialSnapshot={snapshot} />
  }
  if (activity === 'yuanding-sansheng' || activity === 'lingchong-jingwu') {
    return <GroupedRankingDetails type={activity} account={account} generation={generation} />
  }
  return <AnalysisDetails activity={activity} account={account} generation={generation} />
}

export function ResourceRankingPanel({ account, selected, onSelect, snapshot }: {
  account: ReactRouteServices['account']
  selected: ResourceActivityType | null
  onSelect: (value: ResourceActivityType) => void
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <RankingPanel title="资源榜" activities={resourceActivities} selected={selected} onSelect={onSelect} empty="暂无资源榜活动记录">
    {selected && <ResourceDetails key={`${generation}:${selected}`} activity={selected} account={account}
      generation={generation} snapshot={snapshot} />}
  </RankingPanel>
}
