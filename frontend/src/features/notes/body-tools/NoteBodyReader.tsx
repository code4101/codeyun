import React, { lazy, Suspense } from 'react'
import type { NoteNode } from '@/api/noteRepository'
import { LinkBodyTool } from './LinkBodyTool'
import { NoteBodyDocument } from './NoteBodyDocument'
import { detectNoteBodyTool } from './noteBodyTool'
import styles from './noteBodyTool.module.css'

const ReadonlyPlate = lazy(() => import('@/components/rich-text/PlateEditor').then(({ PlateEditor }) => ({ default: PlateEditor })))

export type ReadonlyNoteBody = Pick<NoteNode, 'id' | 'title' | 'content' | 'format_type' | 'version' | 'updated_at'>

export function NoteBodyReader({ note, editable, showToolbar = true, onEdit }: {
  note: ReadonlyNoteBody
  editable?: boolean
  showToolbar?: boolean
  onEdit?: () => void
}) {
  const content = note.content ?? ''
  const tool = detectNoteBodyTool(note.format_type, content)
  if (tool.kind === 'link') {
    return <LinkBodyTool key={tool.url} url={tool.url} noteTitle={note.title} onEdit={editable && showToolbar ? onEdit : undefined} />
  }
  if (tool.kind === 'source-link') {
    return <div className={styles.weeklySource}>
      <a href={tool.url} target="_blank" rel="noopener noreferrer">{tool.url}</a>
    </div>
  }

  const isPlate = note.format_type === 'plate'
  const formatLabel = isPlate ? 'Plate' : note.format_type === 'markdown' ? 'Markdown' : 'HTML'
  return <section className={isPlate ? `${styles.documentBody} ${styles.plate}` : styles.documentBody} aria-label="笔记正文工具">
    {showToolbar && <header className={styles.toolBar}>
      <span className={styles.toolName}>正文</span>
      <span className={styles.toolMeta}>{formatLabel}</span>
      <span className={styles.charCount}>{content.length.toLocaleString()} 字符</span>
      {editable && <button type="button" className={styles.editButton} onClick={onEdit}>编辑</button>}
    </header>}
    {!content.trim() ? <div className={styles.emptyBody}>暂无正文</div>
      : isPlate ? <Suspense fallback={null}>
        <ReadonlyPlate key={note.id} modelValue={content} readOnly />
      </Suspense>
      : <div className={styles.documentSheet}>
        <NoteBodyDocument document={{
          id: String(note.id),
          title: note.title,
          content,
          format: tool.format,
          revision: String(note.version ?? note.updated_at ?? ''),
          capabilities: { canEdit: false, canAnnotate: false },
        }} />
      </div>}
  </section>
}
