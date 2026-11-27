import React, { useSyncExternalStore } from 'react'
import type { FanxiuExchangeActivitySnapshot } from '@/api/fanxiu/activities'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ExchangeActivityDetails } from './ExchangeActivityDetails'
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

export function TopActivityPanel({ account, selected, onSelect, snapshot }: {
  account: ReactRouteServices['account']
  selected: GameplayActivityType
  onSelect: (value: GameplayActivityType) => void
  snapshot: FanxiuExchangeActivitySnapshot | null
}) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const label = gameplayActivities.find(option => option.value === selected)?.label ?? ''
  return <RankingPanel title="玩法榜" activities={gameplayActivities} selected={selected} onSelect={onSelect}>
    {selected === 'shengxian-hui'
      ? <StoredRankingDetails type={selected} initialSnapshot={snapshot} />
      : <ExchangeActivityDetails key={`${generation}:${selected}`} account={account} generation={generation}
        type={selected} label={label} initialSnapshot={snapshot} />}
  </RankingPanel>
}
