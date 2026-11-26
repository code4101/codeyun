import React, { type CSSProperties } from 'react'
import { flushSync } from 'react-dom'
import { createRoot } from 'react-dom/client'
import type { AccountSession } from '@/features/account/accountSession'
import { createNoteSheetWorkspaceController, type NoteSheetWorkspaceProps } from './noteSheetWorkspaceController'
import '@/directives/contextMenu.css'
import './noteSheetWorkspace.css'

type WorkspaceController = ReturnType<typeof createNoteSheetWorkspaceController>
type WorkspaceView = ReturnType<WorkspaceController['getView']>
type WorkspaceEvents = Parameters<typeof createNoteSheetWorkspaceController>[2]

function NoteSheetWorkspace({ view, controller, className }: {
  view: WorkspaceView
  controller: WorkspaceController
  className?: string
}) {
  const classes = ['note-sheet-workspace', className,
    view.isContentHeightMode && 'is-content-height', view.isStudentLookupViewActive && 'is-lookup-view']
  const frameClasses = ['sheet-frame', !view.shouldRenderSheetContent && 'is-empty',
    view.hasFrozenColumns && 'has-frozen-columns', view.hasFrozenRows && 'has-frozen-rows']
  return <div className={classes.filter(Boolean).join(' ')} style={view.workspaceStyle as CSSProperties}>
    {view.shouldRenderSheetContent && (view.showBackButton || view.showUserIdentity) && <div className="sheet-topbar">
      {view.showBackButton && <button type="button" className="sheet-login-button" onClick={controller.goBack}>
        {view.backLabel}
      </button>}
      {view.showUserIdentity && <div className="sheet-user-slot">
        {view.userIdentityLabel
          ? <span className="sheet-user-identity">{view.userIdentityLabel}</span>
          : <button type="button" className="sheet-login-button" onClick={controller.openLoginPage}>登录</button>}
      </div>}
    </div>}

    {view.shouldRenderSheetContent && <div ref={controller.setFormulaBarHost} className="sheet-formula-bar" />}
    {view.isStudentLookupViewActive && <section ref={controller.setStudentLookupHost} className="sheet-student-lookup"
      style={view.studentLookupStyle as CSSProperties | undefined} />}

    {view.shouldShowOriginalSheetArea && <div ref={controller.setSheetFrame} className={frameClasses.filter(Boolean).join(' ')}
      aria-busy={view.loading || undefined}>
      {view.shouldMountOriginalHotTable ? <>
        <div key={view.hotTableInstanceKey} ref={controller.setGridHost} className="ht-theme-main" />
        {view.hotTableFailure && <div className="sheet-empty-state" role="alert">表格网格加载失败，请刷新页面重试。</div>}
      </> : <div className="sheet-empty-state">{view.emptyText}</div>}
      {view.showRichTextToolbar && <div ref={controller.setRichTextToolbarHost} />}
      {view.loading && <div className="sheet-loading-mask" aria-hidden="true"><span /></div>}
    </div>}

    {view.pageStatusText && <div className="sheet-pagination-bar">
      <div className="sheet-pagination-status">{view.pageStatusText}</div>
      {view.effectivePaginationEnabled && <div ref={controller.setPaginationHost} />}
    </div>}
  </div>
}

/** Commit the host refs before the controller runs its post-render grid and focus effects. */
export function mountNoteSheetWorkspace(host: HTMLElement, props: NoteSheetWorkspaceProps, account: AccountSession,
  events: WorkspaceEvents = {}, className?: string) {
  const controller = createNoteSheetWorkspaceController(props, account, events)
  const root = createRoot(host)
  const render = (view: WorkspaceView) => flushSync(() => root.render(
    <NoteSheetWorkspace view={view} controller={controller} className={className} />,
  ))
  const stopRendering = controller.watchView(render)
  let disposed = false
  function dispose() {
    if (disposed) return
    disposed = true
    stopRendering()
    // The host may be removing this subtree in its own React commit.
    queueMicrotask(() => {
      try { controller.dispose() }
      finally { root.unmount() }
    })
  }
  try {
    render(controller.getView())
    controller.mount()
  } catch (error) {
    dispose()
    throw error
  }
  return { controller, dispose }
}
