import React, { forwardRef } from 'react'
import { SharedNoteEditor, type SharedNoteEditorHandle, type SharedNoteEditorProps } from '@/features/notes/components/SharedNoteEditor'
import { noteKey, type NoteNode } from '@/api/noteModel'

export interface ActivityNotePanelProps {
  note?: NoteNode
  loading: boolean
  draftKey?: string | null
  documentHref?: string
  pending: boolean
  save: NonNullable<SharedNoteEditorProps['onSave']>
  notice: SharedNoteEditorProps['notice']
  onChange: NonNullable<SharedNoteEditorProps['onUpdate']>
}

export const ActivityNotePanel = forwardRef<SharedNoteEditorHandle, ActivityNotePanelProps>(function ActivityNotePanel({
  note, loading, draftKey, documentHref, pending, save, notice, onChange,
}, ref) {
  return <>
    <div className="section-row">
      <h4>星图笔记</h4>
      {pending ? <span className="section-count">未创建</span>
        : note && documentHref && <a className="section-count activity-note-open-button"
          href={documentHref} target="_blank" rel="noopener noreferrer" title="打开独立文档">
          文档 {noteKey(note.id)}
          <svg viewBox="0 0 1024 1024" aria-hidden="true">
            <path fill="currentColor" d="M768 256H353.6a32 32 0 1 1 0-64H800a32 32 0 0 1 32 32v448a32 32 0 0 1-64 0z" />
            <path fill="currentColor" d="M777.344 201.344a32 32 0 0 1 45.312 45.312l-544 544a32 32 0 0 1-45.312-45.312z" />
          </svg>
        </a>}
    </div>
    <div className="activity-note-editor" style={{ display: 'contents' }}>
      <SharedNoteEditor ref={ref} modelValue={note} loading={loading} draftStorageKey={draftKey}
        onSave={save} notice={notice} onSaved={onChange}
        emptyText="活动笔记加载中..." editorLayout="flow" editorMinHeight={250}
        readonly={note?.can_edit === false} showPrivateToggle={false} lockTitle lockNoteForm />
    </div>
  </>
})
