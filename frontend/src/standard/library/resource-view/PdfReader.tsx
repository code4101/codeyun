import React, { lazy, Suspense, useLayoutEffect, useRef, type ComponentProps } from 'react'
import type { ReaderContextMenuActions } from '../library/readerMenuRequest'
import { ReaderDockLayout } from '../library/ReaderDockLayout'
import { ReaderTocTree } from '../library/ReaderTocTree'
import { PdfDocumentOutline } from './PdfDocumentOutline'
import { PdfBookSearch } from './PdfBookSearch'
import { PdfBookOcrControl } from './PdfBookOcrControl'
import { PdfInfoPanel } from './PdfInfoPanel'
import { PdfReaderToolbar } from './PdfReaderToolbar'
import { PdfPageFind } from './PdfPageFind'
import { PdfSectionReader } from './PdfSectionReader'
import { PdfStageStatus } from './PdfStageStatus'
import { PdfContinuousViewport, PdfFacingViewport, PdfSingleViewport } from './PdfViewports'
import { PdfShareDialog } from './PdfShareDialog'
import { usePdfReader, type PdfReaderEnvironment } from './usePdfReader'
import './pdfReader.css'

const ReaderQaPanel = lazy(() => import('../library/ReaderQaPanel'))
const ReaderNotesPanel = lazy(() => import('../library/ReaderNotesPanel'))

export type PdfReaderProps = {
  environment: PdfReaderEnvironment
  themeClass: string
  dock: Pick<ComponentProps<typeof ReaderDockLayout>, 'layout' | 'tools' | 'actions' | 'request' | 'contentOnly' | 'central'>
  contextMenu: (event: MouseEvent, read: () => ReaderContextMenuActions) => void
}

export function PdfReader(props: PdfReaderProps) {
  const { documentId, owner } = props.environment
  return <PdfReaderContent key={`${owner ?? 'guest'}:${documentId}`} {...props} />
}

function PdfReaderContent({ environment, themeClass, dock, contextMenu }: PdfReaderProps) {
  const reader = usePdfReader(environment)
  const { active, immersive, columns, owner } = environment
  const { detail, page, pageCount, source, readingView, cropEnabled, canManage, pdfError,
    loading, error, contentLoading, previewAvailable } = reader
  const revision = detail?.content_hash || ''
  const original = readingView === 'pdf'
  const canShowOriginal = original && detail && (source || previewAvailable)
  const stage = useRef<HTMLElement>(null)
  const wheel = useRef(reader.onWheel)
  wheel.current = reader.onWheel
  useLayoutEffect(() => {
    const element = stage.current!
    const onWheel = (event: WheelEvent) => wheel.current(event)
    element.addEventListener('wheel', onWheel, { passive: false })
    return () => element.removeEventListener('wheel', onWheel)
  }, [])
  const openContextMenu = useRef((event: MouseEvent) => contextMenu(event, reader.readMenu)).current

  function tool(id: string, visible: boolean) {
    if (id === 'outline') return <section className="reader-navigation-panel">
      {reader.chapterOutline.items.length
        ? <ReaderTocTree items={reader.chapterOutline.items} activeId={readingView === 'ocr' ? reader.ocrActiveId : reader.chapterOutline.activeId}
            storageKey={`codeyun.pdf.chapter-outline.${detail?.id}`} onSelect={reader.navigateChapterOutline} />
        : <p className="outline-empty">当前页暂无章节大纲</p>}
    </section>
    if (!detail) return null
    switch (id) {
      case 'toc':
        return <section className="reader-navigation-panel">
          <PdfDocumentOutline session={reader.outlineSession} outlineLevel={reader.outlineLevel} splitLevel={reader.chapterOutline.level}
            currentPage={page} pageCount={pageCount || 1} themeClass={themeClass}
            onLevel={reader.setOutlineLevel} onSelect={reader.navigateOutline} onSearch={reader.openSectionSearch} />
        </section>
      case 'search':
        return <PdfBookSearch pdfId={detail.id} scope={reader.searchScope} outline={readingView === 'structured' ? reader.entries : undefined}
          onClearScope={reader.clearScope} onNavigate={reader.navigateSearch} onSelectEntry={reader.navigateSearchEntry} />
      case 'ocr':
        return <PdfBookOcrControl pdfId={detail.id} revision={revision} active={visible && active} canControl={canManage} />
      case 'info':
        return <PdfInfoPanel key={`${detail.id}:${revision}`} active={visible && active}
          info={{ id: detail.id, revision, role: detail.access.role, total: pageCount, page: reader.renderedPage || page,
            zoom: reader.zoom, mimeType: detail.mime_type, sizeBytes: detail.size_bytes }} />
      case 'qa':
        return <Suspense fallback={null}><ReaderQaPanel resourceType="pdf" resourceId={String(detail.id)}
          bookTitle={detail.title} page={page} owner={owner} navigate={source => { if (source.page) reader.goToPage(source.page) }} /></Suspense>
      case 'notes':
        return <Suspense fallback={null}><ReaderNotesPanel resourceType="pdf" resourceId={String(detail.id)}
          bookTitle={detail.title} chapterId={reader.notesChapterId} items={reader.notesTree} owner={owner} active={visible} /></Suspense>
      default: return null
    }
  }

  function originalViewport() {
    if (!canShowOriginal || !detail) return contentLoading && <PdfStageStatus kind="loading" message="PDF 加载中" />
    const shared = { pdfId: detail.id, revision, source, page, cropEnabled, ownerId: owner,
      canPreview: previewAvailable, onScale: reader.setRenderedZoom, onTextReady: reader.setTextRoot }
    if (!immersive) return <PdfContinuousViewport {...shared} start={1} end={pageCount} zoom={reader.zoom}
      pageSize={{ width: detail.metadata.page_width_points || 612, height: detail.metadata.page_height_points || 792 }}
      scrollRequest={reader.scrollRequest} onPage={reader.onContinuousPage} onLoadError={reader.recover} />
    if (columns === 2) return <PdfFacingViewport {...shared} total={pageCount} onLoadError={reader.recover} />
    return <PdfSingleViewport {...shared} preferOcr={Boolean(reader.findRequest)} onRendering={reader.onRendering}
      onRendered={reader.onRendered} onLoadError={reader.onSingleError} />
  }

  return <section className={`reader-embedded pdf-resource-page library-reader-theme-dialog ${themeClass}`}>
    <ReaderDockLayout {...dock} contentScroll="auto" renderTool={tool} renderTitle={() => null} renderActions={() => null}
      onContextMenu={openContextMenu}>
      <section ref={stage} className="pdf-stage" tabIndex={0}>
        <PdfReaderToolbar state={reader.toolbar} actions={reader.actions} />
        <PdfPageFind surface={reader.surface} enabled={readingView !== 'ocr'} active={active}
          continuous={readingView === 'structured'} request={reader.findRequest} />
        {detail && !loading && !original && pageCount > 0 && !reader.waitingForSectionLink && <PdfSectionReader key={`${readingView}:${reader.textReload}`}
          continuous={readingView === 'structured'} entries={reader.entries} outlineIds={reader.outlineIds} scopeId={reader.chapterOutline.scopeId}
          total={pageCount} pdfId={detail.id} page={page} active={active} revision={revision} onReady={reader.setTextReader}
          onSource={reader.showOriginal} onLocation={reader.handleTextLocation} onTextReady={reader.setTextRoot} />}
        {loading ? <PdfStageStatus kind="loading" message="正在读取 PDF 信息…" />
          : error || (original && pdfError && !previewAvailable)
            ? <PdfStageStatus kind="error" message={error || pdfError} busy={contentLoading} onRetry={detail ? reader.reload : undefined} />
            : reader.waitingForSectionLink ? <PdfStageStatus kind="loading" message="正在定位章节…" />
              : original && originalViewport()}
        {original && pdfError && previewAvailable && <PdfStageStatus kind="preview" message="原文件加载失败，当前以页面预览阅读。"
          busy={contentLoading} onRetry={reader.reload} />}
      </section>
    </ReaderDockLayout>
    {canManage && detail && reader.sharing && <PdfShareDialog documentId={detail.id} onClose={reader.closeShare} />}
  </section>
}
