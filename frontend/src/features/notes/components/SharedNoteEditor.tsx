import React, { forwardRef, useImperativeHandle, useLayoutEffect, useReducer, useRef, useState, type ReactNode } from 'react'
import type { NoteNode } from '@/api/noteRepository'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import { ensureNoteTypePaletteLoaded, getOrderedNodeTypes } from '../nodeConfig'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from '../noteTypePaletteState'
import { createNoteEditorSession, type NoteEditorOptions } from '../noteEditorSession'
import type { NoteConflictRequest } from '../noteEditorPersistence'
import { SharedNoteEditorView, type EditorSlot } from './SharedNoteEditorView'
import { NoteConflictDialog } from './NoteConflictDialog'
import { NoteHelpDialog } from './NoteHelpDialog'
import { NoteTypeManagerDialog } from './NoteTypeManagerDialog'

type Session = ReturnType<typeof createNoteEditorSession>
type SessionEvents = Parameters<typeof createNoteEditorSession>[1]
export type EditorScope = { note: NoteNode; readonly: boolean }

export interface SharedNoteEditorProps extends NoteEditorOptions {
  agent?: SessionEvents['agent']
  notice?: SessionEvents['notice']
  onUpdate?: SessionEvents['onUpdate']
  onSaved?: SessionEvents['onSaved']
  onDraft?: SessionEvents['onDraft']
  onDirty?: SessionEvents['onDirty']
  onEditBody?: SessionEvents['onEditBody']
  onScope?: (scope: EditorScope | undefined) => void
  outlet?: (slot: EditorSlot, scope: EditorScope) => ReactNode
}

export interface SharedNoteEditorHandle {
  flush: Session['flush']
  organize: Session['organize']
  focus: Session['focus']
  /** Legacy hosts call this before their DOM is removed. */
  dispose: Session['dispose']
}

interface PendingConflict {
  request: NoteConflictRequest
  format?: string
  scope: string
  settle: (keep: boolean) => void
}

function conflictScope(props: NoteEditorOptions) {
  return JSON.stringify([String(props.modelValue?.id ?? ''), props.draftStorageKey ?? null,
    Boolean(props.readonly || props.modelValue?.can_edit === false)])
}

function loadPalette(force = false) {
  void ensureNoteTypePaletteLoaded(force).catch(error => console.warn('Failed to load note category palette', error))
}

const presentationOptions = [
  'headerTargets', 'toolTargets', 'editorLayout', 'editorMinHeight', 'loading', 'emptyText',
  'showPrivateToggle', 'lockTitle', 'lockNodeType', 'lockNoteForm', 'readonly', 'readonlyPresentation',
  'bodyReading', 'compact', 'agentDocumentId',
] as const satisfies readonly (keyof NoteEditorOptions)[]

export const SharedNoteEditor = forwardRef<SharedNoteEditorHandle, SharedNoteEditorProps>(function SharedNoteEditor(props, ref) {
  // Session lifetime and committed options live outside render. A discarded React
  // render must not install new permissions, save callbacks or document identity.
  const current = useRef<Session | null>(null)
  const latest = useRef(props)
  const [revision, render] = useReducer((value: number) => value + 1, 0)
  const pending = useRef<PendingConflict | undefined>(undefined)
  const [conflict, setConflict] = useState<PendingConflict>()
  const [helpOpen, setHelpOpen] = useState(false)
  const [categoryManager, setCategoryManager] = useState<string>()
  const [message, setMessage] = useState<HtmlEditorNotice>()

  function finishConflict(choice: PendingConflict, keep: boolean) {
    if (pending.current !== choice) return
    pending.current = undefined
    setConflict(undefined)
    choice.settle(keep)
  }

  function dispose() {
    current.current?.dispose()
    current.current = null
    const choice = pending.current
    pending.current = undefined
    choice?.settle(false)
  }

  function notify(notice: HtmlEditorNotice) {
    if (latest.current.notice) latest.current.notice(notice)
    else setMessage(notice)
  }

  useLayoutEffect(() => {
    let previousSavedNote = latest.current.modelValue
    const session = createNoteEditorSession(latest.current, {
      onUpdate: note => latest.current.onUpdate?.(note),
      onSaved: note => {
        const prior = String(previousSavedNote?.id) === String(note.id) ? previousSavedNote : undefined
        const wasAnchor = (prior?.weight ?? 0) >= 2
        const isAnchor = (note.weight ?? 0) >= 2
        const cachedAsAnchor = Object.prototype.hasOwnProperty.call(getNoteTypePaletteState().items, `anchor:${note.id}`)
        if (wasAnchor !== isAnchor || (!prior && cachedAsAnchor) || (isAnchor && note.title !== prior?.title)) {
          loadPalette(true)
        }
        previousSavedNote = note
        latest.current.onSaved?.(note)
      },
      onDraft: note => latest.current.onDraft?.(note),
      onDirty: dirty => latest.current.onDirty?.(dirty),
      onEditBody: () => latest.current.onEditBody?.(),
      onViewChange: render,
      notice: notify,
      agent: latest.current.agent,
      chooseConflict(request, format) {
        if (current.current !== session) return Promise.resolve(false)
        const previous = pending.current
        if (previous) finishConflict(previous, false)
        return new Promise<boolean>(settle => {
          const choice = { request, format, settle, scope: conflictScope(latest.current) }
          pending.current = choice
          setConflict(choice)
        })
      },
    })
    current.current = session
    latest.current.onDirty?.(false)
    session.mount()
    const unsubscribe = subscribeNoteTypePalette(render)
    render()
    return () => { unsubscribe(); dispose() }
  }, [])

  useLayoutEffect(() => {
    const changed = presentationOptions.some(key => latest.current[key] !== props[key])
    latest.current = props
    current.current?.setOptions(props)
    if (changed) render()
  }, [props])

  useLayoutEffect(() => {
    void current.current?.receive().catch(error => console.error(error))
    const choice = pending.current
    if (choice && choice.scope !== conflictScope(latest.current)) finishConflict(choice, false)
  }, [props.modelValue, props.modelValue?.can_edit, props.readonly, props.draftStorageKey])

  useLayoutEffect(() => {
    current.current?.connectAgentDocument(props.agentDocumentId || '')
  }, [props.agentDocumentId])

  useImperativeHandle(ref, () => ({
    flush: () => current.current?.flush() ?? Promise.resolve(true),
    organize: async () => {
      if (!current.current) throw new Error('请先切换到 Plate 正文编辑模式')
      return current.current.organize()
    },
    focus: () => current.current?.focus() ?? false,
    dispose,
  }), [])

  const session = current.current
  const note = session?.note
  const readonly = session?.readonly ?? true
  const scope = note ? { note, readonly } : undefined
  const showProperties = Boolean(note && session?.hasProperties && !latest.current.loading)
  const categoryIdentity = showProperties && !session?.lockCategory ? String(note?.id) : undefined
  const paletteGeneration = getNoteTypePaletteState().generation
  useLayoutEffect(() => { if (showProperties) loadPalette() }, [showProperties, paletteGeneration])
  useLayoutEffect(() => { setCategoryManager(undefined) }, [categoryIdentity])
  useLayoutEffect(() => {
    latest.current.onScope?.(note && { note: { ...note }, readonly })
  }, [revision, note, readonly, props.onScope])
  useLayoutEffect(() => {
    if (!message) return
    const timer = window.setTimeout(() => setMessage(undefined), 3000)
    return () => window.clearTimeout(timer)
  }, [message])

  if (!session) return null
  const model = session.getView({
    categories: showProperties ? getOrderedNodeTypes(note?.start_at) : [],
    onCategoryOpen: () => loadPalette(true),
    onCategoryHelp: () => setHelpOpen(true),
    onCategoryManage: () => setCategoryManager(categoryIdentity),
  })
  return <>
    <SharedNoteEditorView model={model} outlet={slot => scope && props.outlet?.(slot, scope)} />
    {helpOpen && <NoteHelpDialog onClose={() => setHelpOpen(false)} />}
    {categoryIdentity !== undefined && categoryManager === categoryIdentity && <NoteTypeManagerDialog
      onClose={() => setCategoryManager(undefined)} onSaved={text => {
        setCategoryManager(undefined)
        notify({ kind: 'success', message: text })
      }} />}
    {conflict && <NoteConflictDialog request={conflict.request} format={conflict.format} resolve={keep => {
      if (conflict.scope === conflictScope(latest.current)) finishConflict(conflict, keep)
    }} />}
    {message && <div className={`shared-note-notice is-${message.kind}`} role={message.kind === 'error' ? 'alert' : 'status'}>
      {message.message}
    </div>}
  </>
})
