import React, { lazy, Suspense, useCallback, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ComponentProps } from 'react'
import { extractRichTextOutline } from '@/components/rich-text/document'
import { EbookEditingToolbar, EbookSyncDialog } from './EbookEditingTools'
import { EbookImagePreview } from './EbookImagePreview'
import { EbookSearchPanel } from './EbookSearchPanel'
import { EbookViewport, type EbookViewportContent } from './EbookViewport'
import { ReaderChapterOutline } from './ReaderChapterOutline'
import { ReaderDockLayout } from './ReaderDockLayout'
import { ReaderTocTree } from './ReaderTocTree'
import { createEbookSession } from './ebookSession'
import { EBOOK_PAGE_MAX_WIDTH } from './ebookPageGeometry'
import { appendReaderHeadings, chapterOutlineHeadings, splitReaderTree, type ReaderTreeItem } from './readerTree'
import type { EbookSearchArticle } from './ebookFullText'
import type { ReaderContextMenuActions } from './readerMenuRequest'

const ReaderQaPanel = lazy(() => import('./ReaderQaPanel'))
const ReaderNotesPanel = lazy(() => import('./ReaderNotesPanel'))
const noTool = () => null
const noItems: ReaderTreeItem[] = []
const noCorpus: EbookSearchArticle[] = []

interface Props {
  bookId: string
  owner?: number
  chapterAnchor?: string
  pageSize: number
  paginated: boolean
  active: boolean
  immersive: boolean
  columns: number
  canPersist: () => boolean
  title: (value: string) => void
  notify: (kind: 'info' | 'error', message: string) => void
  setStatus: (value: string) => void
  setTurn: (turn: (delta: number) => void) => void
  dock: Omit<ComponentProps<typeof ReaderDockLayout>, 'renderTool' | 'renderTitle' | 'renderActions'>
  themeClass: string
  contextMenu: (event: MouseEvent, read: () => ReaderContextMenuActions) => void
}

function readOutlineLevel(key: string) {
  try {
    const level = Number(localStorage.getItem(key))
    return [1, 2, 3, 4].includes(level) ? level : 0
  } catch { return 0 }
}

export function EbookReader(props: Props) {
  const { bookId, owner, chapterAnchor, pageSize, paginated, active, immersive, columns, dock, themeClass, contextMenu } = props
  const latest = useRef(props)
  latest.current = props
  const [session] = useState(() => createEbookSession({ bookId, canPersist: () => latest.current.canPersist(),
    title: value => latest.current.title(value), notify: (kind, message) => latest.current.notify(kind, message) }))
  const state = useSyncExternalStore(session.subscribe, session.getSnapshot)
  const { data, chapter, heading, draft, fontSize, page, pageCount } = state
  const levelKey = `codeyun.reader.outline-level.${bookId}`
  const [outlineLevel, setLevel] = useState(() => readOutlineLevel(levelKey))
  const tree = data?.tree ?? noItems
  const readingMaxWidth = EBOOK_PAGE_MAX_WIDTH + (dock.layout.regions.left.visible && dock.layout.regions.left.active.length ? 0 : 290)
    + (dock.layout.regions.right.visible && dock.layout.regions.right.active.length ? 0 : 220)
  const isPaginated = (immersive || paginated) && !draft

  useLayoutEffect(() => {
    session.configure({ active, immersive, columns, readingMaxWidth, paginated }, chapterAnchor, pageSize)
  }, [session, active, immersive, columns, readingMaxWidth, paginated, chapterAnchor, pageSize])
  useLayoutEffect(() => {
    window.addEventListener('keydown', session.keydown)
    window.addEventListener('resize', session.resize)
    return () => {
      window.removeEventListener('keydown', session.keydown)
      window.removeEventListener('resize', session.resize)
      session.dispose()
    }
  }, [session])
  useLayoutEffect(() => {
    if (active) latest.current.setTurn(session.turn)
  }, [active, session])
  useLayoutEffect(() => {
    if (!active) return
    const first = page + 1
    const last = Math.min(pageCount, first + columns - 1)
    latest.current.setStatus(`${first === last ? first : `${first}–${last}`} / ${pageCount}`)
  }, [active, page, pageCount, columns])

  const editorDocument = useMemo(() => draft?.kind === 'article' && chapter.document ? {
    ...chapter.document, id: `${bookId}:${draft.id}:editing`, title: chapter.title, content: draft.value,
    capabilities: { ...chapter.document.capabilities, canAnnotate: false },
  } : null, [bookId, chapter, draft])
  const outline = useMemo(() => editorDocument ? extractRichTextOutline(editorDocument) : chapter.outline, [editorDocument, chapter.outline])
  const split = useMemo(() => {
    if (!outlineLevel) return null
    const items = appendReaderHeadings(tree, chapter.anchor, outline.filter((item, index) => index !== 0 || item.level !== 1))
    const selected = items.some(item => item.id === `heading:${heading}`) ? `heading:${heading}` : chapter.anchor
    return splitReaderTree(items, selected, outlineLevel)
  }, [tree, chapter.anchor, outline, heading, outlineLevel])
  const openMenu = useCallback((event: MouseEvent) => contextMenu(event, session.menuActions), [contextMenu, session])
  const setFontSize = useCallback((value: number) => { void session.adjustFontSize(value - session.getSnapshot().fontSize) }, [session])
  const viewportContent: EbookViewportContent = draft?.kind === 'article'
    ? { kind: 'article-editor', document: editorDocument, onChange: session.setDraft }
    : draft?.kind === 'source' ? { kind: 'source-editor', value: draft.value, filename: draft.filename, onChange: session.setDraft }
      : { kind: 'reader', document: chapter.document, chapterId: chapter.anchor, anchorText: chapter.text, active: active && !state.loading }

  function renderTool(id: string, visible: boolean) {
    if (id === 'toc') return <ReaderTocTree items={split?.toc ?? tree} activeId={split?.tocActiveId ?? chapter.anchor}
      storageKey={`codeyun.reader.tree.${bookId}`} onSelect={session.select}
      outline={{ level: outlineLevel, themeClass, onSelect(level) {
        setLevel(level)
        try { localStorage.setItem(levelKey, String(level)) } catch { /* Session-only preference. */ }
      } }} />
    if (id === 'search') return <EbookSearchPanel corpus={data?.index.corpus ?? noCorpus} resetVersion={state.searchVersion}
      onSelect={session.search} onClear={session.clearSearch} />
    if (id === 'outline') return <section className="reader-navigation-panel">
      {split ? <ReaderTocTree items={split.outline} activeId={split.outlineActiveId}
        storageKey={`codeyun.reader.split-outline.${bookId}`} onSelect={session.select} />
        : chapterOutlineHeadings(outline, chapter.title).length
          ? <ReaderChapterOutline items={outline} activeId={heading} documentTitle={chapter.title} onSelect={session.navigateHeading} />
          : <ReaderTocTree items={tree} activeId={chapter.anchor}
            storageKey={`codeyun.reader.outline-chapters.${bookId}`} onSelect={session.select} />}
    </section>
    if (!data || state.loading) return null
    if (id === 'qa') return <Suspense fallback={null}><ReaderQaPanel resourceType="rich-text" resourceId={data.book.id}
      bookTitle={data.book.title} chapterId={chapter.anchor} chapterTitle={chapter.title} owner={owner}
      navigate={source => { if (source.chapter_id) void session.navigate(source.chapter_id) }} /></Suspense>
    if (id === 'notes') return <Suspense fallback={null}><ReaderNotesPanel resourceType="rich-text" resourceId={data.book.id}
      bookTitle={data.book.title} chapterId={chapter.anchor} items={tree} owner={owner} active={active && visible} /></Suspense>
    return null
  }

  const articleIndex = data?.toc.findIndex(item => item.anchor === chapter.anchor) ?? -1
  return <>
    <ReaderDockLayout {...dock} central={dock.central && { ...dock.central, fontSize, onFontSize: setFontSize }}
      contentScroll="hidden" onContextMenu={openMenu} onResized={session.resize}
      renderTool={renderTool} renderTitle={noTool} renderActions={noTool}>
      {draft && <EbookEditingToolbar saving={state.saving} onCancel={session.cancelEdit} onSave={session.saveEdit} />}
      <EbookViewport content={viewportContent} loading={state.loading} error={state.error} fontSize={fontSize}
        readingMaxWidth={readingMaxWidth} pages={isPaginated ? { geometry: state.geometry, index: page, count: pageCount,
          previous: page > 0 || immersive && articleIndex > 0,
          next: page + columns < pageCount || immersive && articleIndex < (data?.toc.length ?? 0) - 1 } : null}
        setViewport={session.setViewport} onScroll={session.onScroll} onContextMenu={openMenu}
        onRetry={session.load} onTurn={session.turn} canPersist={session.allowed} onLink={session.followLink}
        onError={message => props.notify('error', message)} />
    </ReaderDockLayout>
    {active && state.syncPreview && <EbookSyncDialog preview={state.syncPreview} busy={state.syncing} error={state.syncError}
      onConfirm={session.applySync} onClose={session.closeSync} />}
    {active && state.image && <EbookImagePreview url={state.image} onClose={session.closeImage} />}
  </>
}
