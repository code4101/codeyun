import React, { useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ReductionControls } from './ReductionControls'
import { ReductionResults } from './ReductionResults'
import { useReductionModel } from './useReductionModel'
import { useReductionWorkspace } from './useReductionWorkspace'
import './reduction.css'

export default function AiReduction({ account }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <ReductionWorkspace key={account.getGeneration()} /> : null
}

function ReductionWorkspace() {
  const workspace = useReductionWorkspace()
  const model = useReductionModel()
  return <main className="ai-reduction-page">
    <header className="hero-panel"><h1>AI归纳</h1></header>
    {workspace.error && <p role="alert" className="operation-error">{workspace.error}</p>}
    <div className="workspace-grid">
      <ReductionControls workspace={workspace} model={model} />
      <ReductionResults workspace={workspace} model={model} />
    </div>
  </main>
}
