import React, { lazy, Suspense, useState, useSyncExternalStore } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import { StorageDashboard } from './StorageDashboard'
import './storage.css'

const StorageAnalysis = lazy(() => import('./StorageAnalysis'))
const StorageMaintenance = lazy(() => import('./StorageMaintenance'))
const panes = [
  ['dashboard', '仪表盘'], ['analysis', '资源分析'], ['maintenance', '维护治理'],
] as const
type Pane = typeof panes[number][0]

export default function StorageManager({ account, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  if (!session.token || !session.user?.is_superuser) return null
  return <StorageWorkspace key={account.getGeneration()} openTreeSize={() => navigation.push('/cluster/treesize')} />
}

function StorageWorkspace({ openTreeSize }: { openTreeSize: () => void }) {
  const [active, setActive] = useState<Pane>('dashboard')
  const [visited, setVisited] = useState<ReadonlySet<Pane>>(() => new Set(['dashboard']))
  const [revision, setRevision] = useState(0)

  function select(pane: Pane) {
    setVisited(current => current.has(pane) ? current : new Set([...current, pane]))
    setActive(pane)
  }
  const changed = () => setRevision(value => value + 1)

  return <main className="storage-maintenance">
    <h1>存储维护中心</h1>
    <div className="storage-actions" role="group" aria-label="存储维护视图">
      {panes.map(([pane, title]) => <button key={pane} type="button" aria-pressed={active === pane}
        onClick={() => select(pane)}>{title}</button>)}
    </div>
    <div hidden={active !== 'dashboard'}>
      <StorageDashboard revision={revision} openAnalysis={() => select('analysis')}
        openMaintenance={() => select('maintenance')} openTreeSize={openTreeSize} />
    </div>
    {visited.has('analysis') && <div hidden={active !== 'analysis'}>
      <Suspense fallback={<p role="status">正在加载资源分析</p>}>
        <StorageAnalysis revision={revision} onChange={changed} />
      </Suspense>
    </div>}
    {visited.has('maintenance') && <div hidden={active !== 'maintenance'}>
      <Suspense fallback={<p role="status">正在加载维护治理</p>}>
        <StorageMaintenance revision={revision} onChange={changed} />
      </Suspense>
    </div>}
  </main>
}
