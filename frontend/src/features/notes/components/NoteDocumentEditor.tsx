import React, { forwardRef, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react'
import { fetchNoteDoc } from '@/api/noteDocuments'
import { type NoteNode, noteKey } from '@/api/noteModel'
import { submitConversationDraft } from '@/api/agentTasks'
import { useDocumentAgentTasks } from '../../agent-tasks/documentAgentTasks'
import { createNoteDocSession } from '../noteDocSession'
import { getNoteDocRequestToken, takePrefetchedNoteDoc } from '../noteDocPrefetch'
import { SharedNoteEditor, type SharedNoteEditorHandle, type SharedNoteEditorProps } from './SharedNoteEditor'
import './noteDocumentEditor.css'

type View = {
  ref: string | null
  phase: 'idle' | 'loading' | 'ready' | 'unavailable' | 'error'
  note: NoteNode | null
  load: number
}
const empty: View = { ref: null, phase: 'idle', note: null, load: 0 }
const agent = { connect: useDocumentAgentTasks, submit: submitConversationDraft }
const canEditNote = (note: NoteNode | null) => Boolean(note?.can_edit && note.access?.capabilities.can_edit_content !== false)

interface NoteDocumentEditorProps {
  documentRef: string | null
  reading?: boolean
  readonly?: boolean
  compact?: boolean
  showPrivateToggle?: boolean
  unavailableText?: string
  notice?: SharedNoteEditorProps['notice']
  outlet?: SharedNoteEditorProps['outlet']
  onState?: (note: NoteNode | null, canEdit: boolean) => void
  onLoaded?: (note: NoteNode | null, documentRef: string | null) => void
}

export interface NoteDocumentEditorHandle {
  flush: SharedNoteEditorHandle['flush']
  focus: SharedNoteEditorHandle['focus']
  organize: SharedNoteEditorHandle['organize']
  dispose: () => void
  updateNote: (id: NoteNode['id'], change: (note: NoteNode) => NoteNode) => void
}

/** The graph supplies its own editing permission and the body requires its document ACL too. */
export const NoteDocumentEditor = forwardRef<NoteDocumentEditorHandle, NoteDocumentEditorProps>(function NoteDocumentEditor(props, ref) {
  const editor = useRef<SharedNoteEditorHandle>(null)
  const latest = useRef(props)
  const active = useRef<View>(empty)
  const lifetime = useRef<ReturnType<typeof startLifecycle> | null>(null)
  const [view, setView] = useState<View>(empty)
  const [notice, setNotice] = useState('')
  const reportedLoad = useRef(0)
  const publish = (next: View) => { active.current = next; setView(next) }
  const flush = () => editor.current?.flush() ?? Promise.resolve(true)

  function startLifecycle() {
    let stopped = false
    let request = 0
    let reading: AbortController | undefined
    let handoff: Promise<boolean> | undefined

    const session = createNoteDocSession({
      current: () => active.current.note,
      reload: noteRef => load(noteRef, true),
      onRemoteChangeWhileDirty: () => setNotice('文档数据有新版本，本次编辑将在保存时自动合并'),
    })

    async function load(noteRef: string | null, fresh = false) {
      const version = ++request
      reading?.abort()
      if (stopped) return
      if (!fresh) {
        session.disconnect()
        if (active.current.note && active.current.ref !== noteRef && !latest.current.readonly) {
          handoff ??= flush().catch(() => false)
          const flushed = handoff
          await flushed
          if (handoff === flushed) handoff = undefined
        }
        if (stopped || version !== request) return
        session.setDirty(false)
        setNotice('')
        publish({ ref: noteRef, phase: noteRef ? 'loading' : 'idle', note: null, load: noteRef ? 0 : version })
      }
      if (!noteRef) return

      const controller = new AbortController()
      reading = controller
      const token = getNoteDocRequestToken()
      const prefetched = fresh ? undefined : takePrefetchedNoteDoc(noteRef)
      try {
        const detail = prefetched ? await prefetched : await fetchNoteDoc(noteRef, controller.signal)
        if (stopped || version !== request) return
        if (token !== getNoteDocRequestToken()) {
          void load(noteRef, fresh)
          return
        }
        publish({ ref: noteRef, phase: detail ? 'ready' : 'unavailable', note: detail, load: version })
        if (!detail) session.disconnect()
        else if (!fresh) session.connect(noteRef, { reconnect: Boolean(prefetched) })
      } catch {
        if (stopped || version !== request) return
        if (fresh && active.current.note) {
          setNotice('文档重新读取失败，请稍后重试')
          return
        }
        publish({ ref: noteRef, phase: 'error', note: null, load: version })
      }
    }

    function dispose() {
      if (stopped) return
      stopped = true
      reading?.abort()
      session.disconnect()
      editor.current?.dispose()
    }

    return { session, load, dispose }
  }

  useLayoutEffect(() => {
    const mounted = startLifecycle()
    lifetime.current = mounted
    return () => { mounted.dispose(); lifetime.current = null }
  }, [])
  useLayoutEffect(() => { latest.current = props })
  useLayoutEffect(() => {
    void lifetime.current?.load(props.documentRef)
  }, [props.documentRef])

  const editable = canEditNote(view.note)
  useLayoutEffect(() => {
    latest.current.onState?.(view.note, editable)
    if (view.load && reportedLoad.current !== view.load) {
      reportedLoad.current = view.load
      latest.current.onLoaded?.(view.note, view.ref)
    }
  }, [view, editable])
  useImperativeHandle(ref, () => ({
    flush,
    focus: () => editor.current?.focus() ?? false,
    organize: async () => {
      if (!editor.current) throw new Error('请先切换到 Plate 正文编辑模式')
      return editor.current.organize()
    },
    dispose: () => lifetime.current?.dispose(),
    updateNote: (id, change) => {
      const previous = active.current
      if (previous.note && noteKey(previous.note.id) === noteKey(id)) publish({ ...previous, note: change(previous.note) })
    },
  }), [])

  const session = lifetime.current?.session
  return <div className="note-document-editor">
    {view.phase === 'loading' && <p className="note-document-state" role="status">正在读取文档…</p>}
    {view.phase === 'unavailable' && <p className="note-document-state" role="status">
      {props.unavailableText ?? `无法读取文档 #${view.ref}：文档不存在或你没有读取权限。`}
    </p>}
    {view.phase === 'error' && <p className="note-document-state" role="alert">文档读取失败。
      <button type="button" onClick={() => void lifetime.current?.load(props.documentRef)}>重试</button>
    </p>}
    {notice && <p className="note-document-state" role="status">{notice}</p>}
    {session && view.note && <SharedNoteEditor ref={editor} modelValue={view.note}
      readonly={Boolean(props.readonly || props.reading || !editable)} readonlyPresentation compact={props.compact}
      showPrivateToggle={props.showPrivateToggle} notice={props.notice}
      agentDocumentId={view.ref} agent={agent} editorLayout="fill" outlet={props.outlet}
      onSave={session.save} onSaveKeepalive={session.saveKeepalive} onDirty={session.setDirty}
      onSaved={updated => {
        if (noteKey(active.current.note?.id) === noteKey(updated.id)) publish({ ...active.current, note: updated })
      }} />}
  </div>
})
