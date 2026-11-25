import React, { useCallback, useSyncExternalStore } from 'react'
import {
  getFanxiuSpiritBeastHall, getFanxiuSpiritBeastNote, saveFanxiuSpiritBeastHall, saveFanxiuSpiritBeastNote,
} from '@/api/fanxiu/inventory'
import type { ReactRouteServices } from '@/router/reactRoute'
import { InventoryHallPage } from '../components/InventoryHallPage'
import type { InventoryHallSource } from '../components/useInventoryHall'

const storageKey = 'fanxiu:spirit-beast-hall'
const source: InventoryHallSource<'lingshou' | 'shengshou'> = {
  sections: [
    { key: 'lingshou', title: '2.1 灵兽' },
    { key: 'shengshou', title: '2.2 圣兽' },
  ],
  idPrefix: 'spirit-beast',
  loadSnapshot: getFanxiuSpiritBeastHall,
  saveSnapshot: saveFanxiuSpiritBeastHall,
  getNote: getFanxiuSpiritBeastNote,
  saveNote: saveFanxiuSpiritBeastNote,
}

type Account = ReactRouteServices['account']

function editKey(user: ReturnType<Account['getSnapshot']>['user']) {
  if (!user || (user.username !== '凡修手游' && !user.is_superuser)) return null
  return `${storageKey}:${user.id ?? user.username}`
}

export default function SpiritBeastHallRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  const draftKey = editKey(user)
  const isCurrentAccount = useCallback(() => account.getGeneration() === generation
    && editKey(account.getSnapshot().user) === draftKey, [account, draftKey, generation])

  return <InventoryHallPage key={`${generation}:${draftKey ?? 'read'}`} title="道具仓库 · 2 灵兽"
    draftKey={draftKey} paneKey={`${storageKey}:split-pane-height`}
    notePath="/api/fanxiu/inventory/spirit-beast-notes" source={source} isCurrentAccount={isCurrentAccount} />
}
