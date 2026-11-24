import React, { type ComponentProps } from 'react'
import { AppSidebar } from './components/AppSidebar'
import { AuthorContactDialog } from '@/features/author-contact/AuthorContactDialog'
import type { ReactRouteServices, ReactRouteView } from '@/router/reactRoute'
import './appFrame.css'

interface Props {
  sidebar: ComponentProps<typeof AppSidebar>
  ui: number
  workspace: boolean
  loading: 'navigation' | 'page' | null
  setPageTarget: (target: HTMLDivElement | null) => void
  reactPage: { View: ReactRouteView; key: string; services: ReactRouteServices } | null
}

export function AppFrame({ sidebar, ui, workspace, loading, setPageTarget, reactPage }: Props) {
  return <div className="common-layout" data-ui={ui}>
    <div className="workbench-shell">
      <div className="shell-body">
        <AppSidebar {...sidebar} />
        <main className="shell-center">
          <section className="workbench-pane page-shell-main">
            <div key={reactPage ? 'react' : 'vue'} className={`pane-body${workspace ? '' : ' is-document'}`}
              style={{ overflow: workspace ? 'hidden' : 'auto' }}
              ref={reactPage ? undefined : setPageTarget}>
              {reactPage && <reactPage.View key={reactPage.key} {...reactPage.services} />}
            </div>
            {loading && <div className="page-navigation-loading" role="status" aria-live="polite">
              <span className="page-navigation-spinner" aria-hidden="true" />
              <span>{loading === 'navigation' ? '正在加载页面…' : '正在加载页面内容…'}</span>
            </div>}
          </section>
        </main>
      </div>
    </div>
    <AuthorContactDialog />
  </div>
}
