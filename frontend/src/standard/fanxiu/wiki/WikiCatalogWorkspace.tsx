import React, { lazy, Suspense, useLayoutEffect, useRef, useState } from 'react'
import type { ReactRouteServices } from '@/router/reactRoute'
import '@/directives/contextMenu.css'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { WikiCatalogFilters } from './WikiCatalogFilters'
import { WikiCatalogSidebar } from './WikiCatalogSidebar'
import { createWikiCatalogController } from './wikiCatalogController'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import './wikiCatalogWorkspace.css'

const WikiActivityDetail = lazy(() => import('./WikiActivityDetail'))
const WikiGongfaDetail = lazy(() => import('./WikiGongfaDetail'))
const WikiGongfaOverview = lazy(() => import('./WikiGongfaDetail').then(module => ({ default: module.WikiGongfaOverview })))

type Controller = ReturnType<typeof createWikiCatalogController>
export type WikiCatalogWorkspaceProps = Pick<ReactRouteServices, 'account' | 'navigation' | 'route'> & {
  publish(view: WikiCatalogSnapshot, actions: WikiCatalogActions): void
  snapshot: WikiCatalogSnapshot | null
}

function PaneLoading() {
  return <div className="wiki-pane-loading" role="status" aria-label="正在加载"><span /></div>
}

export default function WikiCatalogWorkspace({ account, navigation, route, publish, snapshot }: WikiCatalogWorkspaceProps) {
  const [controller, setController] = useState<Controller>()
  const [scope, setScope] = useState<HTMLDivElement | null>(null)
  const latest = useRef({ publish, route })
  latest.current = { publish, route }
  useLayoutEffect(() => {
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) lifetime.abort() })
    let current: Controller
    try {
      current = createWikiCatalogController({
        navigation, route: latest.current.route, signal: lifetime.signal,
        publish: (view, actions) => latest.current.publish(view, actions),
      })
    } catch (error) {
      stop()
      lifetime.abort()
      throw error
    }
    setController(current)
    return () => { stop(); lifetime.abort(); current.dispose() }
  }, [account, navigation])
  useLayoutEffect(() => { controller?.setLocation(route) }, [controller, route])
  useLayoutEffect(() => {
    controller?.scheduleVisibleWikiLinks()
  }, [controller, snapshot?.detailLoading, snapshot?.activityDetail, snapshot?.gongfaDetail])
  if (!snapshot || !controller) return null
  const { period, contextMenu, notice } = snapshot
  return <div className="wiki-catalog-host">
    <div ref={setScope} className="fanxiu-resource-hover-scope">
      <div className="fanxiu-wiki-page" onClick={controller.closeContextMenu}>
        {snapshot.facets.length > 0 && <div className="wiki-catalog-filter-slot"><WikiCatalogFilters rows={snapshot.facets} /></div>}
        {snapshot.gongfaOverview && <div className="wiki-gongfa-overview">
          <Suspense fallback={null}><WikiGongfaOverview view={snapshot.gongfaOverview} /></Suspense>
        </div>}
        <div ref={controller.setWorkspaceElement}
          className={`object-workspace${period ? ' activity-time-workspace' : ''}`}
          style={period ? { '--activity-period-pane-height': `${period.height}px` } as React.CSSProperties : undefined}>
          <aside ref={controller.setListElement} className="object-list" aria-busy={snapshot.loading}
            style={period ? { height: `${period.height}px` } : undefined}>
            <WikiCatalogSidebar {...snapshot.sidebar} />
            {snapshot.loading && <PaneLoading />}
          </aside>
          {period && <div className={`activity-period-resizer${period.resizing ? ' is-resizing' : ''}`}
            role="separator" aria-orientation="horizontal" title="拖拽调整日程与详情高度"
            onMouseDown={event => controller.startActivityPeriodPaneResizing(event.nativeEvent)}>
            <span className="activity-period-resizer-indicator" />
          </div>}
          <main ref={controller.setDetailElement} className="object-detail" aria-busy={snapshot.detailLoading}>
            {snapshot.gongfaDetail ? <div className="wiki-gongfa-detail">
              <Suspense fallback={null}><WikiGongfaDetail view={snapshot.gongfaDetail} /></Suspense>
            </div> : snapshot.activityDetail ? <div className="wiki-activity-detail">
              <Suspense fallback={null}><WikiActivityDetail view={snapshot.activityDetail} /></Suspense>
            </div> : <div className="empty-state">未选择{snapshot.objectLabel}</div>}
            {snapshot.detailLoading && <PaneLoading />}
          </main>
        </div>
        {contextMenu && <div className="wiki-context-menu" style={{ left: contextMenu.x, top: contextMenu.y }}
          onClick={event => event.stopPropagation()} onContextMenu={event => event.preventDefault()}>
          <button type="button" onClick={controller.openContextMenuTarget}>在独立页面打开</button>
        </div>}
        {notice && <div className={`wiki-catalog-notice is-${notice.kind}`}
          role={notice.kind === 'error' ? 'alert' : 'status'}>{notice.message}</div>}
      </div>
      <div className="fanxiu-resource-hover-scope"><FanxiuResourceHover scope={scope} /></div>
    </div>
  </div>
}
