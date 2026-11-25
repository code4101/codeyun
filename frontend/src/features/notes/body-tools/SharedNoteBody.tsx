import React, { lazy, Suspense } from 'react'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import type { PlateEditorHandle, PlateEditorOptions } from '@/components/rich-text/plateFrameController'
import { NoteBodyReader, type ReadonlyNoteBody } from './NoteBodyReader'
import { SourceHtmlNoteEditor, type SourceEditKind } from './SourceHtmlNoteEditor'

export type NoteBodyEditKind = SourceEditKind | 'editor'

export interface SharedNoteBodyProps {
  note: ReadonlyNoteBody
  readonly: boolean
  reading: boolean
  sourceHtml: boolean
  layout: 'fill' | 'flow'
  embedded?: boolean
  showToolbar?: boolean
  minHeight?: number
  submitDraft?: PlateEditorOptions['submitDraft']
  agentCapability?: PlateEditorOptions['agentCapability']
  bindPlate: (value: PlateEditorHandle | null) => void
  save: () => void
  editBody: () => void
  beginSourceEdit: () => void
  endSourceEdit: () => void
  onChange: (value: string, kind: NoteBodyEditKind) => void
  onNotice: (notice: HtmlEditorNotice) => void
}

const Plate = lazy(() => import('@/components/rich-text/PlateEditor').then(({ PlateEditor }) => ({ default: PlateEditor })))
const Html = lazy(() => import('@/components/rich-text/HtmlNoteEditor').then(({ HtmlNoteEditor }) => ({ default: HtmlNoteEditor })))

/** Each body type owns its DOM. Persistence, permissions and document identity belong to the note session. */
export function SharedNoteBody({ note, readonly, reading, sourceHtml, layout, embedded, showToolbar,
  minHeight, submitDraft, agentCapability, bindPlate, save, editBody, beginSourceEdit, endSourceEdit, onChange, onNotice,
}: SharedNoteBodyProps) {
  const content = note.content ?? ''
  if (reading) return <NoteBodyReader key={note.id} note={note} editable={!readonly} showToolbar={false} onEdit={editBody} />
  if (sourceHtml) return <SourceHtmlNoteEditor key={note.id} value={content} readOnly={readonly} layout={layout}
    beginEdit={beginSourceEdit} endEdit={endSourceEdit} onChange={onChange}
    onCopyResult={ok => onNotice({ kind: ok ? 'success' : 'error', message: ok ? '已复制图片链接' : '复制失败' })} />

  const update = (value: string) => { if (!readonly) onChange(value, 'editor') }
  return <Suspense fallback={<div role="status" className="note-body-loading">加载正文中…</div>}>
    {note.format_type === 'plate' || note.format_type === 'markdown'
      ? <Plate key={`${note.id}:${note.format_type}`} ref={bindPlate} modelValue={content} readOnly={readonly}
        markdown={note.format_type === 'markdown'} submitDraft={submitDraft} agentCapability={agentCapability}
        onChange={update} onSave={save} onImageUploadError={message => onNotice({ kind: 'error', message })} />
      : <Html key={note.id} modelValue={content} readOnly={readonly} layout={layout} embedded={embedded}
        showToolbar={showToolbar} showWrapToggle={showToolbar} minHeight={minHeight} onChange={update} onNotice={onNotice} />}
  </Suspense>
}
