import React from 'react'
import type { FanxiuExchangeActivitySnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { LegacyRankingDetails, type RankingActivityLoader } from '../schedule/LegacyRankingDetails'
import { RankingPanel } from '../schedule/RankingPanel'
import { StoredRankingDetails } from '../schedule/StoredRankingDetails'

const gameplayActivities = [
  { label: '云梦试剑', value: 'yunmeng-trial' },
  { label: '仙缘夺魁', value: 'xianyuan-duokui' },
  { label: '虚天殿', value: 'xutian-palace' },
  { label: '魔道入侵', value: 'magic-invasion' },
  { label: '兽渊探秘', value: 'beast-abyss' },
  { label: '天地弈局', value: 'tiandi-yiju' },
  { label: '升仙会', value: 'shengxian-hui' },
] as const

export type GameplayActivityType = typeof gameplayActivities[number]['value']
export const defaultGameplayActivity = gameplayActivities[0].value
export function isGameplayActivityType(value: unknown): value is GameplayActivityType {
  return gameplayActivities.some(option => option.value === value)
}

const exchangePage = () => import('../xutian-palace/page.vue')
const legacyDetails: Partial<Record<GameplayActivityType, RankingActivityLoader>> = {
  'magic-invasion': () => import('../magic-invasion/page.vue'),
  'beast-abyss': () => import('../beast-abyss/page.vue'),
}
const exchangeDetails = {
  'yunmeng-trial': { activityType: 'yunmeng-trial', activityName: '云梦试剑' },
  'xianyuan-duokui': { activityType: 'xianyuan-duokui', activityName: '仙缘夺魁' },
  'xutian-palace': { activityType: 'xutian-palace', activityName: '虚天殿' },
  'tiandi-yiju': {
    activityType: 'tiandi-yiju', activityName: '天地弈局', comparativeRankingScope: 'alliance',
    comparativeRankingTitle: '宗门/位面排名', comparativeRankingSubjectLabel: '宗门/位面',
  },
} satisfies Partial<Record<GameplayActivityType, Record<string, string>>>

export function TopActivityPanel({ account, selected, onSelect, snapshot }: {
  account: ReactRouteServices['account']
  selected: GameplayActivityType
  onSelect: (value: GameplayActivityType) => void
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  const details = selected in exchangeDetails ? exchangeDetails[selected as keyof typeof exchangeDetails] : undefined
  return <RankingPanel title="玩法榜" activities={gameplayActivities} selected={selected} onSelect={onSelect}>
    {selected === 'shengxian-hui'
      ? <StoredRankingDetails type={selected} initialSnapshot={snapshot} />
      : <LegacyRankingDetails key={selected} load={legacyDetails[selected] ?? exchangePage}
        details={details} account={account} snapshot={snapshot} />}
  </RankingPanel>
}
