import React, { lazy, Suspense, useEffect, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import type { FreebillDataset } from '@/api/freebill'
import type { AccountSession } from '@/features/account/accountSession'
import type { NoteSheetNavigation } from '../../notes/components/noteSheetGridContract'
import { FreebillCategories } from './FreebillCategories'
import { FreebillRecordEditor } from './FreebillRecordEditor'
import { FreebillToolbar } from './FreebillToolbar'
import { FreebillTrendPanel } from './FreebillTrendPanel'
import {
  createFreebillWorkspaceController,
  type FreebillNotice,
  type FreebillWorkspaceController,
} from './freebillWorkspaceController'
import './freebillWorkspace.css'

const FreebillProgramBar = lazy(() => import('./FreebillProgramBar'))
const FreebillSheetPanel = lazy(() => import('./FreebillSheetPanel'))

export default function FreebillWorkspace({ dataset, navigation, account }: {
  dataset: FreebillDataset
  navigation: NoteSheetNavigation
  account: AccountSession
}) {
  const [controller, setController] = useState<FreebillWorkspaceController | null>(null)
  useEffect(() => {
    const generation = account.getGeneration()
    const workspace = createFreebillWorkspaceController(dataset, navigation)
    // Retire requests as soon as the session changes, before React commits the new route.
    const stopAccount = account.subscribe(() => {
      if (account.getGeneration() !== generation) workspace.dispose()
    })
    setController(workspace)
    void workspace.start()
    return () => {
      stopAccount()
      workspace.dispose()
    }
  }, [account, dataset, navigation])
  return controller
    ? <WorkspaceView controller={controller} account={account} />
    : <p className="freebill-workspace-status" role="status">正在加载账单…</p>
}

function WorkspaceView({ controller, account }: { controller: FreebillWorkspaceController; account: AccountSession }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getSnapshot)
  return <div className="freebill-page" aria-busy={view.loading}>
    <FreebillToolbar view={view.toolbar} />
    <Suspense fallback={null}>
      <FreebillProgramBar {...view.backendFilter} />
      <FreebillProgramBar {...view.frontendFilter} />
    </Suspense>
    <main className="freebill-analytics-layout">
      <FreebillTrendPanel view={view.trend} actions={controller.trendActions} />
      <FreebillCategories {...view.categories} />
    </main>
    <section className="freebill-workspace-sheets" aria-busy={view.sheetLoading}>
      <div className="freebill-workspace-sheet-title">
        <h2>星云表格</h2>
        <span>{view.dbPath}</span>
      </div>
      <Suspense fallback={null}>
        <FreebillSheetPanel view={view.sheets} actions={controller.sheetActions} account={account}
          emptyText={view.sheetEmptyText} filter={<Suspense fallback={null}><FreebillProgramBar {...view.sheetFilter} /></Suspense>} />
      </Suspense>
      {view.sheetLoading && <Loading label="正在刷新星云表格" />}
    </section>
    {view.recordEditor && <FreebillRecordEditor key={view.recordEditor.kind} view={view.recordEditor} />}
    {view.loading && <Loading label="正在加载账单" />}
    <Notices notices={view.notices} />
  </div>
}

function Loading({ label }: { label: string }) {
  return <div className="freebill-workspace-loading" role="status" aria-label={label}>
    <span className="freebill-toolbar-spinner" aria-hidden="true" />
  </div>
}

function Notices({ notices }: { notices: FreebillNotice[] }) {
  const groups = new Map<HTMLElement, FreebillNotice[]>()
  for (const notice of notices) {
    const target = notice.dialog?.open ? notice.dialog : document.body
    const group = groups.get(target)
    if (group) group.push(notice)
    else groups.set(target, [notice])
  }
  return Array.from(groups, ([target, group]) => createPortal(<div className="freebill-workspace-notices">
    {group.map(({ id, tone, message }) => <div key={id} role={tone === 'error' ? 'alert' : 'status'}
      className={`freebill-workspace-notice is-${tone}`}>{message}</div>)}
  </div>, target, group[0]?.id))
}
