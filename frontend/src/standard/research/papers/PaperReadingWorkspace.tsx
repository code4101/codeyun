import React, { lazy, Suspense, useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { bounded, defaultDockSizes, maximumDockSize, minimumDockSizes, type DockTool } from '@/components/docking/dockLayout'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { useScrollTail } from '@/components/useScrollTail'
import { PaperMetaHeader } from '@/features/research/paper/PaperMetaHeader'
import type { FaqDraft, FaqSource } from '@/features/research/paper/paperFaq'
import { availablePaperTools } from '@/features/research/paper/paperToolDefinitions'
import { RouteLink } from '@/router/RouteLink'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { papersPath } from './paperDiscoveryData'
import type { PaperReadingTarget, PaperReadingTargets } from './paperReadingTools'
import type { PaperDetail } from './route'
import styles from './papers.module.css'

const PaperPdf = lazy(() => import('@/features/research/paper/PaperPdf'))
const PaperArticle = lazy(() => import('@/features/research/paper/PaperArticle'))
const PaperFaq = lazy(() => import('@/features/research/paper/PaperFaq.tsx'))
const PaperTenQuestions = lazy(() => import('@/features/research/paper/PaperTenQuestions.tsx'))
const legacyLayoutKey = 'computer-use:paper-workbench'
const layoutKey = `${legacyLayoutKey}:dock`

function createReadingDock(paper: PaperDetail) {
  const tools: DockTool[] = [
    ...(paper.has_html ? [{ id: 'toc', title: '目录', icon: 'outline', position: 'left', open: window.innerWidth >= 1400 } as const] : []),
    ...availablePaperTools(paper.id).map(tool => ({ ...tool, icon: tool.dockIcon ?? 'document', position: 'right' } as const)),
  ]
  const dock = createWorkbenchDockState(layoutKey, tools)
  try {
    if (localStorage.getItem(layoutKey)) return dock
    const saved = JSON.parse(localStorage.getItem(legacyLayoutKey) || 'null')
    if (!saved) return dock
    const layout = structuredClone(dock.getSnapshot().layout)
    for (const side of ['left', 'right'] as const) {
      const pane = saved[side], region = layout.regions[side]
      if (!pane) continue
      const selected = region.tools.includes(pane.tool) ? pane.tool : region.tools[0]
      if (typeof pane.open === 'boolean') region.active = pane.open && selected ? [selected] : []
      const width = typeof pane.ratio === 'number' ? pane.ratio * window.innerWidth : pane.width
      if (typeof width === 'number' && Number.isFinite(width)) {
        region.size = bounded(width, defaultDockSizes[side], minimumDockSizes[side], maximumDockSize)
      }
    }
    dock.restore(layout)
  } catch { /* An unavailable or invalid preference does not prevent reading. */ }
  return dock
}

export default function PaperReadingWorkspace({ paper, services }: { paper: PaperDetail; services: ReactRouteServices }) {
  const { navigation } = services
  const [generation] = useState(() => services.account.getGeneration())
  const [dock] = useState(() => createReadingDock(paper))
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const [targets, setTargets] = useState<PaperReadingTargets>({})
  const [faqDraft, setFaqDraft] = useState<FaqDraft | null>(null)
  const saveFaq = useCallback((draft: FaqDraft) => { setFaqDraft(draft); dock.open('paper-faq') }, [dock])
  const consumeFaq = useCallback(() => setFaqDraft(null), [])
  function openSource(value: FaqSource) {
    if (!value.ai || !value.session) return
    window.location.assign(`/cluster/lingnet#sessions/${value.ai}/${encodeURIComponent(value.session)}`)
  }
  const scroll = useScrollTail('y')
  const refs = useMemo(() => {
    const result: Partial<Record<PaperReadingTarget, React.RefCallback<HTMLDivElement>>> = {}
    for (const name of ['toc'] as const) {
      result[name] = node => setTargets(previous => previous[name] === node ? previous : { ...previous, [name]: node })
    }
    return result
  }, [])
  const title = paper.meta?.title || paper.id
  useEffect(() => { if (!paper.has_html) document.title = title }, [paper.has_html, title])

  return <div className={styles.readingWorkspace}>
    <WorkbenchDock layout={layout} tools={dock.tools} actions={dock} request={request}
      header={<nav className={styles.paperNavigation} aria-label="论文导航">
        <RouteLink navigation={navigation} to={compatibilityHref({ path: papersPath, query: { c: paper.collection.id }, hash: '' })}>
          ← 论文库 · {paper.collection.name}
        </RouteLink>
      </nav>}
      renderTitle={() => null} renderActions={() => null}
      renderTool={id => {
        if (id === 'paper-faq') return <Suspense fallback={<p role="status">正在加载问答…</p>}>
          <PaperFaq paper={paper.id} draft={faqDraft} onConsumed={consumeFaq} onOpenSource={openSource} />
        </Suspense>
        if (id === 'paper-ten-questions') return <Suspense fallback={<p role="status">正在读取论文分析…</p>}>
          <PaperTenQuestions paper={paper.id} />
        </Suspense>
        return <div ref={refs[id as PaperReadingTarget]} className={styles.paperToolSlot} />
      }}
    >
      <div className={`${styles.paperScroll} paper-src`} ref={scroll.frame}>
        <div className={styles.paperBody} ref={scroll.body}>
          {paper.has_html ? <Suspense fallback={<p role="status">正在加载阅读器…</p>}>
            <PaperArticle paper={paper.id} meta={paper.meta} navigation={navigation} routePath={services.route.path}
              refBase={`${papersPath}/${encodeURIComponent(paper.id)}`} tocTo={targets.toc ?? null}
              isCurrentAccount={() => services.account.getGeneration() === generation}
              onOpenSource={openSource} />
          </Suspense> : <>
            {paper.meta && <header className={styles.pdfHeading}>
              <h1>{title}</h1>
              <PaperMetaHeader meta={paper.meta} navigation={navigation} />
            </header>}
            <Suspense fallback={<p role="status">正在加载阅读器…</p>}><PaperPdf paper={paper.id} title={title} /></Suspense>
          </>}
        </div>
      </div>
    </WorkbenchDock>
  </div>
}
