import React, { useRef } from 'react'
import type { RichTextOutlineItem } from '@/components/rich-text/document'
import { chapterOutlineHeadings } from './readerTree'
import { useReaderOverflowTail } from './useReaderOverflowTail'
import './readerChapterOutline.css'

export function ReaderChapterOutline({ items, activeId, documentTitle, onSelect }: {
  items: RichTextOutlineItem[]
  activeId: string
  documentTitle: string
  onSelect: (id: string) => void
}) {
  const view = useRef<HTMLElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const headings = chapterOutlineHeadings(items, documentTitle)
  const minimum = headings.length ? Math.min(...headings.map(item => item.level)) : 1
  useReaderOverflowTail(view, content)

  return <nav ref={view} className="rich-text-outline-list" aria-label="大纲">
    <div ref={content}>
      {headings.map(item => <button key={item.id} type="button" className="rich-text-outline-item library-reader-single-line-title"
        title={item.title} aria-current={item.id === activeId ? 'location' : undefined}
        style={{ paddingInlineStart: `calc(2px + ${Math.max(0, item.level - minimum)} * var(--reader-tree-indent, 12px))` }}
        onClick={() => onSelect(item.id)}>{item.title}</button>)}
    </div>
  </nav>
}
