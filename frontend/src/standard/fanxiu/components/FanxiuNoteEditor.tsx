import React, { useLayoutEffect, useRef } from 'react'
import type { NoteNode } from '@/api/noteRepository'
import { toFanxiuPayload } from '@/api/fanxiuNoteHelpers'
import { SharedNoteEditor } from '@/features/notes/components/SharedNoteEditor'
import type { EditableNotePatch } from '@/features/notes/noteAutoSave'
import { putJsonKeepalive } from '@/utils/keepaliveRequest'

export interface FanxiuNoteEditorProps {
  keepalivePath: string
  keepalivePayload?: (patch: Partial<NoteNode>) => Partial<NoteNode>
  note: NoteNode
  readonly: boolean
  canSave: () => boolean
  save: (note: NoteNode, patch?: EditableNotePatch) => Promise<NoteNode>
  onChange: (note: NoteNode) => void
}

export function FanxiuNoteEditor(props: FanxiuNoteEditorProps) {
  const latest = useRef(props)
  useLayoutEffect(() => { latest.current = props }, [props])
  return <SharedNoteEditor modelValue={props.note} readonly={props.readonly} emptyText="文档加载中..."
    editorLayout="flow" lockTitle lockNodeType lockNoteForm
    onSave={(note, patch) => latest.current.save(note, patch)}
    onSaveKeepalive={(note, patch) => {
      const current = latest.current
      if (!current.canSave()) return
      const payload = patch && Object.keys(patch).length ? patch : note
      putJsonKeepalive(current.keepalivePath, toFanxiuPayload(current.keepalivePayload?.(payload) ?? payload))
    }}
    onSaved={note => latest.current.onChange(note)} />
}
