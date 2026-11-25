import React, { useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'
import type { PdfReadingPage } from '@/api/pdfDocuments'
import { createPdfSectionReader, type PdfSectionReaderHandle, type PdfSectionReaderInput } from './pdfSectionReaderController'
import { ocrOutlineSections } from './ocrOutlineSections'
import { readingFlow, type ReadingItem } from './ocrReadingFlow'
import { trimReadingPage } from './ocrSectionBoundary'
import { spatialRunText } from './ocrTypography'
import './pdfSectionReader.css'

interface Props extends PdfSectionReaderInput {
  onSource: (page: number) => void
  onReady?: (reader: PdfSectionReaderHandle) => void
}

function headingText(block: PdfReadingPage['blocks'][number]) {
  const runs = block.runs
  return block.kind === 'heading' && runs?.length && runs.map(run => run.text).join('').replace(/\s/g, '') === block.text.replace(/\s/g, '')
    ? spatialRunText(runs) : block.text
}

function ReadingBlock({ item, continuous, recognizing, recognize, openSource }: {
  item: ReadingItem
  continuous?: boolean
  recognizing: number | null
  recognize: (page: number) => void
  openSource: (page: number) => void
}) {
  const { block, page } = item
  if (!block) return <div className="missing" data-source-pages={page}>
    {item.unresolved ? '章节边界尚未定位 ' : <>第 {page} 页尚未识别 <button type="button" disabled={recognizing !== null}
      onClick={() => recognize(page)}>{recognizing === page ? '识别中…' : '识别此页'}</button></>}
    {(item.unresolved || continuous) && <button type="button" onClick={() => openSource(page)}>查看原文</button>}
  </div>
  const Tag = block.kind === 'heading' ? 'h2' : 'p'
  return <Tag className="ocr-text-block" data-source-pages={item.sources.map(source => source.page).join(',')}
    style={{ fontSize: `${block.font_scale || 1}em`, textIndent: block.kind === 'paragraph' ? `${block.indent_em}em` : '0',
      textAlign: block.kind === 'heading' ? block.align : 'justify' }}>{headingText(block)}</Tag>
}

export function PdfSectionReader(props: Props) {
  const { continuous, scopeId, entries, outlineIds, total, page, onSource, onReady } = props
  const [reader] = useState(createPdfSectionReader)
  const state = useSyncExternalStore(reader.subscribe, reader.snapshot)
  const scroll = useRef<HTMLDivElement>(null)
  const article = useRef<HTMLElement>(null)
  const sentinel = useRef<HTMLButtonElement>(null)

  const sections = useMemo(() => continuous ? [] : ocrOutlineSections(entries, outlineIds, scopeId, total, page),
    [continuous, entries, outlineIds, scopeId, total, page])
  const end = continuous ? total : Math.max(...sections.map(section => section.end))
  const flows = useMemo(() => continuous ? [{ id: 'body', title: '', start: state.firstPage, items: readingFlow(state.pages) }]
    : sections.filter(section => section.start < state.nextPage).map(section => ({ ...section,
      items: readingFlow(state.pages.filter(item => item.page >= section.start && item.page <= section.end).map(item => trimReadingPage(item,
        item.page === section.start && section.hasTitle ? section.title : undefined,
        item.page === section.nextStart ? section.nextTitle : undefined))),
    })), [continuous, sections, state.firstPage, state.nextPage, state.pages])

  useLayoutEffect(() => () => reader.dispose(), [reader])
  useLayoutEffect(() => {
    reader.rendered(state, scroll.current, article.current, sentinel.current)
  }, [reader, state])
  useLayoutEffect(() => {
    reader.configure(props, sections)
    onReady?.(reader)
  }, [reader, props, sections, onReady])

  return <section className="section-reader">
    <div ref={scroll} className="reading-scroll" tabIndex={continuous ? 0 : undefined} onScroll={reader.syncLocation}
      onWheel={event => {
        if (event.deltaY < 0 && !event.ctrlKey && !event.metaKey) reader.requestEarlier()
      }}>
      {continuous && state.firstPage > 1 && <div className="earlier-text">
        <button type="button" disabled={state.loading || state.loadingEarlier} onClick={() => { void reader.loadEarlier() }}>
          {state.earlierError ? '重试加载前文' : state.loadingEarlier ? '加载中…' : '加载前文'}
        </button>
      </div>}
      <div className="reading-flow">
        <article ref={article}>
          {flows.map(section => {
            const Heading = section.id === scopeId ? 'h1' : 'h2'
            return <section key={section.id} data-outline-id={section.id} data-start-page={section.start}>
              {!continuous && <Heading data-outline-heading={section.id}>{section.title}</Heading>}
              {section.items.map(item => <ReadingBlock key={item.key} item={item} continuous={continuous}
                recognizing={state.recognizing} recognize={reader.recognize} openSource={onSource} />)}
            </section>
          })}
          {state.error && <p role="alert">{state.error} <button type="button" onClick={() => { void reader.loadMore() }}>重试</button></p>}
          {state.nextPage <= end && <button type="button" ref={sentinel} disabled={state.loading}
            onClick={() => { void reader.loadMore() }}>{state.loading ? '加载中…' : '继续阅读'}</button>}
        </article>
      </div>
    </div>
  </section>
}
