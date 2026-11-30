import React, { useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { QuotaPanels } from './QuotaPanels'
import { useQuotaSnapshots } from './useQuotaSnapshots'
import './quota.css'

export default function ResetCodex({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  return <QuotaWorkspace key={account.getGeneration()} />
}

function QuotaWorkspace() {
  const { snapshots } = useQuotaSnapshots()
  return <main className="codex-quota-page">
    <QuotaPanels snapshots={snapshots} now={Date.now()} />
  </main>
}
