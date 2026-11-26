import React, { useLayoutEffect, useRef, type CSSProperties } from 'react'
import type { RichTextDocument } from '@/components/rich-text/document'
import { RichTextReaderView } from '@/features/reader/RichTextReaderView'
import type { RichTextReaderActions } from '@/features/reader/mountRichTextDocumentReader'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { EbookSourceEditor } from './EbookEditingTools'
import { LibraryAnnotatedDocument } from './LibraryAnnotatedDocument'
import { ReaderStatus } from './ReaderStatus'
import { EBOOK_PAGE_GAP, type EbookPageGeometry } from './ebookPageGeometry'
import './ebookViewport.css'

export type EbookViewportContent =
  | { kind: 'article-editor'; document: RichTextDocument | null; onChange: (value: string) => void }
  | { kind: 'source-editor'; value: string; filename: string; onChange: (value: string) => void }
  | { kind: 'reader'; document: RichTextDocument | null; chapterId: string; anchorText: string; active: boolean }

export interface EbookViewportProps {
  content: EbookViewportContent
  loading: boolean
  error: string
  fontSize: number
  readingMaxWidth: number
  pages: { geometry: EbookPageGeometry; index: number; count: number; previous: boolean; next: boolean } | null
  setViewport: (element: HTMLDivElement | null) => void
  onScroll: () => void
  onContextMenu: (event: MouseEvent) => unknown
  onRetry: () => void
  onTurn: (direction: -1 | 1) => void
  canPersist: () => boolean
  onLink: RichTextReaderActions['linkActivate']
  onError: (message: string) => void
}

export function EbookViewport({ content, loading, error, fontSize, readingMaxWidth, pages, setViewport,
  onScroll, onContextMenu, onRetry, onTurn, canPersist, onLink, onError }: EbookViewportProps) {
  const viewport = useRef<HTMLDivElement>(null)
  const isEditing = content.kind !== 'reader'
  useLayoutEffect(() => {
    const element = viewport.current!
    setViewport(element)
    element.addEventListener('scroll', onScroll, { passive: true })
    const unregisterContextMenu = registerContextMenuSurface(element)
    return () => {
      unregisterContextMenu()
      element.removeEventListener('scroll', onScroll)
      setViewport(null)
    }
  }, [setViewport, onScroll])
  const style = {
    '--reader-font-size': `${fontSize}px`,
    '--reader-reading-max-width': `${readingMaxWidth}px`,
    '--reader-page-width': pages && `${pages.geometry.width}px`,
    '--reader-page-height': pages && `${pages.geometry.height}px`,
    '--reader-page-inset': pages && `${pages.geometry.inset}px`,
    '--reader-page-column-gap': `${EBOOK_PAGE_GAP}px`,
  } as CSSProperties

  return <>
    {loading ? <ReaderStatus message="正在读取电子书…" />
      : error && <ReaderStatus message={error} error onRetry={onRetry} />}
    <div ref={viewport}
      className={['book-document', isEditing && 'is-editing', pages && 'is-paginated', (loading || error) && 'is-loading'].filter(Boolean).join(' ')}
      aria-busy={loading} style={style}
      onContextMenu={isEditing ? undefined : event => onContextMenu(event.nativeEvent)}>
      {content.kind === 'article-editor' && content.document && <RichTextReaderView
        document={content.document} editable actions={{ contentChange: content.onChange }} />}
      {content.kind === 'source-editor' && <EbookSourceEditor
        value={content.value} filename={content.filename} onChange={content.onChange} />}
      {content.kind === 'reader' && content.document && content.chapterId && <LibraryAnnotatedDocument
        resourceType="rich-text" resourceId={content.document.id}
        document={content.document} chapterId={content.chapterId} anchorText={content.anchorText}
        active={content.active} canPersist={canPersist} onLink={onLink} notify={(_kind, message) => onError(message)} />}
    </div>
    {!loading && !error && pages && <footer className="book-page-controls" aria-label="翻页控制">
      <button type="button" disabled={!pages.previous} onClick={() => onTurn(-1)}>上一页</button>
      <span className="book-page-status" aria-live="polite"><strong>{pages.index + 1}</strong><span>/ {pages.count}</span></span>
      <button type="button" disabled={!pages.next} onClick={() => onTurn(1)}>下一页</button>
    </footer>}
  </>
}
