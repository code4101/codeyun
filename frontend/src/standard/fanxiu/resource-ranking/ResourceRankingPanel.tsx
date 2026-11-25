import React from 'react'
import type { FanxiuExchangeActivitySnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DANDAO_WENDING_OFFICIAL_NAME } from '../dandao-wending/model'
import { LIANTI_FAXIANG_OFFICIAL_NAME } from '../lianti-faxiang/model'
import { LINGCHONG_JINGWU_OFFICIAL_NAME } from '../lingchong-jingwu/model'
import { LegacyRankingDetails, type RankingActivityLoader } from '../schedule/LegacyRankingDetails'
import { PeakraceTotal } from '../schedule/PeakraceTotal'
import { RankingPanel } from '../schedule/RankingPanel'
import { StoredRankingDetails } from '../schedule/StoredRankingDetails'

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

const legacyDetails: Record<Exclude<ResourceActivityType, 'peakrace' | 'xiling-zhengwu'>, RankingActivityLoader> = {
  'lingzhuang-huadao': () => import('../lingzhuang-huadao/page.vue'),
  'yaochi-flower-festival': () => import('../yaochi-flower-festival/page.vue'),
  'yuanding-sansheng': () => import('../yuanding-sansheng/page.vue'),
  'lingchong-jingwu': () => import('../lingchong-jingwu/page.vue'),
  'shequn-lingchong': () => import('../shequn-lingchong/page.vue'),
  'lianti-faxiang': () => import('../lianti-faxiang/page.vue'),
  'dandao-wending': () => import('../dandao-wending/page.vue'),
}

function ResourceDetails({ activity, account, snapshot }: {
  activity: ResourceActivityType
  account: ReactRouteServices['account']
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  if (activity === 'peakrace') return <PeakraceTotal snapshot={snapshot} />
  if (activity === 'xiling-zhengwu') return <StoredRankingDetails type={activity} initialSnapshot={snapshot} />
  return <LegacyRankingDetails load={legacyDetails[activity]} account={account} snapshot={snapshot} />
}

export function ResourceRankingPanel({ account, selected, onSelect, snapshot }: {
  account: ReactRouteServices['account']
  selected: ResourceActivityType | null
  onSelect: (value: ResourceActivityType) => void
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  return <RankingPanel title="资源榜" activities={resourceActivities} selected={selected} onSelect={onSelect} empty="暂无资源榜活动记录">
    {selected && <ResourceDetails key={selected} activity={selected} account={account} snapshot={snapshot} />}
  </RankingPanel>
}
