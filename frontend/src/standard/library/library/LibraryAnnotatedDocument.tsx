import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { createLibraryAnnotation, deleteLibraryAnnotation, fetchLibraryAnnotations, updateLibraryAnnotation, type LibraryAnnotation } from '@/api/libraryAnnotations'
import { errorMessage } from '@/api/httpErrors'
import { RichTextReaderView } from '@/features/reader/RichTextReaderView'
import type { RichTextReaderActions } from '@/features/reader/mountRichTextDocumentReader'
import type { RichTextDocument, RichTextSelection } from '@/components/rich-text/document'
import { BookshelfDialog } from './BookshelfDialog'

type AnnotationDialog = { kind: 'create'; selection: RichTextSelection }
  | { kind: 'edit' | 'delete'; annotation: LibraryAnnotation }

interface Props {
  resourceType: 'skill-book' | 'rich-text'
  resourceId: string
  chapterId: string
  document: RichTextDocument
  anchorText?: string
  active: boolean
  canPersist: () => boolean
  notify: (kind: 'error', message: string) => void
  onLink: RichTextReaderActions['linkActivate']
}

export function LibraryAnnotatedDocument(props: Props) {
  const { resourceType, resourceId, chapterId, document } = props
  return <AnnotatedDocument key={JSON.stringify([resourceType, resourceId, chapterId, document.revision, document.capabilities.canAnnotate])} {...props} />
}

function AnnotatedDocument({ resourceType, resourceId, chapterId, document, anchorText, active, canPersist, notify, onLink }: Props) {
  const host = useRef<HTMLDivElement>(null)
  const [annotations, setAnnotations] = useState<LibraryAnnotation[]>([])
  const [dialog, setDialog] = useState<AnnotationDialog | null>(null)
  const [text, setText] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(document.capabilities.canAnnotate)
  const saving = useRef(false)
  const scope = useRef<AbortController | null>(null)
  const form = useId()
  useLayoutEffect(() => {
    const request = new AbortController()
    scope.current = request
    if (document.capabilities.canAnnotate && canPersist()) {
      void fetchLibraryAnnotations(resourceType, resourceId, chapterId, request.signal)
        .then(items => { if (!request.signal.aborted && canPersist()) setAnnotations(items) }).catch(() => {})
        .finally(() => { if (!request.signal.aborted) setLoading(false) })
    } else {
      setLoading(false)
    }
    return () => { scope.current = null; request.abort() }
  }, [resourceType, resourceId, chapterId, document.capabilities.canAnnotate])
  useLayoutEffect(() => { if (!active) setDialog(null) }, [active])
  const canAnnotate = active && !loading && document.capabilities.canAnnotate

  function open(action: AnnotationDialog) {
    if (!canAnnotate || !canPersist() || saving.current) return
    setText(action.kind === 'edit' ? action.annotation.comment_text : '')
    setError('')
    setDialog(action)
  }

  async function save(action: AnnotationDialog, comment: string, modal: boolean) {
    const request = scope.current
    if (!request || !canAnnotate || !canPersist() || saving.current) return
    saving.current = true
    setBusy(true)
    setError('')
    try {
      if (action.kind === 'create') {
        const { selection } = action
        const annotation = await createLibraryAnnotation({ resource_type: resourceType, resource_id: resourceId, chapter_id: chapterId,
          kind: comment ? 'comment' : 'highlight', color: 'yellow', quote_text: selection.quoteText, prefix_text: selection.prefixText,
          suffix_text: selection.suffixText, start_offset: selection.startOffset, end_offset: selection.endOffset,
          source_revision: document.revision ?? '', comment_text: comment }, request.signal)
        if (!request.signal.aborted) setAnnotations(items => [...items, annotation])
      } else if (action.kind === 'edit') {
        const annotation = await updateLibraryAnnotation(action.annotation.id, { comment_text: comment }, request.signal)
        if (!request.signal.aborted) setAnnotations(items => items.map(item => item.id === annotation.id ? annotation : item))
      } else {
        await deleteLibraryAnnotation(action.annotation.id, request.signal)
        if (!request.signal.aborted) setAnnotations(items => items.filter(item => item.id !== action.annotation.id))
      }
      if (!request.signal.aborted) setDialog(null)
    } catch (reason) {
      if (!request.signal.aborted) {
        if (modal) setError(errorMessage(reason))
        else notify('error', errorMessage(reason))
      }
    } finally {
      saving.current = false
      if (!request.signal.aborted) setBusy(false)
    }
  }

  return <div ref={host} style={{ display: 'contents' }}>
    <RichTextReaderView document={{ ...document, capabilities: { ...document.capabilities, canAnnotate } }}
      anchorText={anchorText} annotations={annotations} actions={{
      linkActivate: onLink,
      annotationCreate: ({ selection, withComment }) => {
        const action = { kind: 'create', selection } as const
        if (withComment) open(action)
        else void save(action, '', false)
      },
      annotationActivate: annotation => open({ kind: 'edit', annotation }),
      annotationDelete: annotation => open({ kind: 'delete', annotation }),
    }} />
    {dialog && active && createPortal(<BookshelfDialog title={dialog.kind === 'delete' ? '删除批注' : dialog.kind === 'edit' ? '编辑批注' : '添加批注'}
      width={420} busy={busy} error={error} onClose={() => setDialog(null)} actions={<>
        <button type="button" disabled={busy} onClick={() => setDialog(null)}>取消</button>
        <button type="submit" form={form} disabled={busy} className="primary">{dialog.kind === 'delete' ? '删除' : '保存'}</button>
      </>}>
      <form id={form} className="bookshelf-dialog-form" onSubmit={event => { event.preventDefault(); void save(dialog, text.trim(), true) }}>
        {dialog.kind === 'delete' ? <p>{dialog.annotation.comment_text ? '删除这条高亮和批注？' : '删除这处高亮？'}</p>
          : <label>{dialog.kind === 'edit' ? '批注内容（留空则保留为纯高亮）' : '写下批注'}
            <textarea value={text} rows={4} onChange={event => setText(event.currentTarget.value)} />
          </label>}
      </form>
    </BookshelfDialog>, host.current?.closest('.reader-immersion-root') ?? window.document.body)}
  </div>
}
