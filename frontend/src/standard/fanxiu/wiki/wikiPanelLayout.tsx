import React, { useLayoutEffect, useRef, useState } from 'react'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import './wikiPanels.css'

export function useWikiPanelLayout(kind: 'atlas' | 'guide') {
  const root = useRef<HTMLElement>(null)
  const [container, setContainer] = useState(0)
  const atlas = kind === 'atlas'
  const available = (viewport: number) => Math.max(
    atlas ? 480 : 460, (container || Math.max(620, viewport - 220)) - (atlas ? 90 : 110),
  )
  const pane = useCatalogPaneHeight({
    storageKey: atlas ? 'fanxiu:wiki:xianyuan-list-pane-height' : 'fanxiu:wiki:guide-video-list-pane-height',
    minimum: atlas ? 180 : 220,
    adaptiveHeight: viewport => Math.max(atlas ? 220 : 250, Math.floor(available(viewport) * (atlas ? 0.46 : 0.58))),
    maximumHeight: viewport => Math.max(atlas ? 260 : 300, available(viewport) - (atlas ? 260 : 190)),
  })
  useLayoutEffect(() => {
    const element = root.current
    if (!element) return
    const measure = () => setContainer(element.clientHeight)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return { root, ...pane }
}

export function WikiPanelSeparator({ controls }: { controls: ReturnType<typeof useWikiPanelLayout>['separator'] }) {
  return <div className="wiki-panel-separator" role="separator" tabIndex={0} aria-orientation="horizontal"
    aria-label="调整列表和详情的比例" title="拖动调整列表和详情的比例" {...controls}><span /></div>
}

export type WikiPanelNotice = { text: string; error?: boolean } | null

export function WikiPanelFeedback({ notice }: { notice: WikiPanelNotice }) {
  return notice ? <p className={`wiki-panel-feedback${notice.error ? ' is-error' : ''}`} role={notice.error ? 'alert' : 'status'}>
    {notice.text}
  </p> : null
}
