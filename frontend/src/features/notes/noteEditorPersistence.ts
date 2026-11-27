import type { NoteNode } from '@/api/noteRepository'
import { createAutoSave, type AutoSaveDraftCandidate } from '../../utils/autoSave'
import { getSaveClientInstanceId } from '../../utils/saveMutationIdentity'
import {
  areEditableNoteSnapshotsEqual, buildEditableNoteExpectedFields, buildEditableNotePatch,
  buildNoteDraftStorageKey, buildScopedNoteDraftStorageKey, cloneEditableNoteSnapshot,
  applyEditableNoteSnapshot, createEditableNoteSnapshot, isEditableNoteSaveConflict, mergeEditableNoteDraft,
  type EditableNoteExpectedFields, type EditableNoteFieldName, type EditableNotePatch,
  type EditableNoteSaveResult, type EditableNoteSnapshot,
} from './noteAutoSave'

export const NOTE_CONTENT_SAVE_DELAY_MS = 1000
const conflictFields = new Set<EditableNoteFieldName>(['title', 'content', 'custom_fields'])
const conflictRetryLimit = 4

export type SaveNote = (note: NoteNode, patch: EditableNotePatch, expectedFields: EditableNoteExpectedFields) => Promise<EditableNoteSaveResult>
export type KeepNote = (note: NoteNode, patch: EditableNotePatch, expectedFields: EditableNoteExpectedFields) => void
export interface NoteConflictRequest {
  kind: 'restore' | 'save'
  draft: AutoSaveDraftCandidate<EditableNoteSnapshot>
  server: EditableNoteSnapshot
  fields: readonly EditableNoteFieldName[]
}

interface Options {
  getSnapshot(): EditableNoteSnapshot | null
  getNote(): NoteNode | undefined
  normalize(note: NoteNode): NoteNode
  apply(snapshot: EditableNoteSnapshot, note?: NoteNode | null): void
  onSwitch(note?: NoteNode): void
  onSaved(): void
  onDraft(note: NoteNode): void
  onDirty(dirty: boolean): void
  onCleanLoad(): void
  captureBody(): void
  chooseConflict(request: NoteConflictRequest): Promise<boolean>
  onExpiredDraft(): void
  onServerChosen(): void
  onError(error: unknown): void
}

interface ReceiveOptions { draftStorageKey?: string | null; save?: SaveNote; keepalive?: KeepNote; readonly?: boolean }

function moveLegacyDraft(source: string | null, target: string | null) {
  if (!source || !target || source === target || typeof window === 'undefined') return
  try {
    if (localStorage.getItem(target) != null) return
    const draft = localStorage.getItem(source)
    if (draft == null) return
    localStorage.setItem(target, draft)
    localStorage.removeItem(source)
  } catch { /* The in-memory snapshot remains available. */ }
}

/** Each document keeps its own autosave state and draft key until its last write settles. */
export function createNoteEditorPersistence(options: Options) {
  type AutoSave = ReturnType<typeof createAutoSave<EditableNoteSnapshot>>
  interface Session {
    id: string
    key: string | null
    note: NoteNode
    readonly: boolean
    autoSave: AutoSave
    recovery: { serverNote: NoteNode } | null
    choosingSaveConflict: boolean
    ownsDraft: boolean
  }

  let active: Session | undefined
  let requestedId: string | null = null
  let requestedKey: string | null = null
  let requestedReadonly = false
  let receiveVersion = 0
  let disposed = false
  let dirtyPending = false

  function isCurrent(session: Session) {
    return !disposed && active === session && requestedId === session.id && requestedKey === session.key && requestedReadonly === session.readonly
  }

  function notifyDirty() {
    if (dirtyPending || disposed) return
    dirtyPending = true
    queueMicrotask(() => {
      dirtyPending = false
      if (!disposed) options.onDirty(Boolean(active?.autoSave.hasUnsavedChanges()))
    })
  }

  function apply(session: Session, snapshot: EditableNoteSnapshot, note?: NoteNode | null) {
    if (note) session.note = note
    if (isCurrent(session)) options.apply(snapshot, note)
  }

  function loadClean(session: Session, snapshot: EditableNoteSnapshot) {
    return session.autoSave.loadSnapshot(snapshot, { draftStrategy: 'discard' }).snapshot ?? snapshot
  }

  function currentSource(session: Session) {
    const current = active === session ? options.getNote() : undefined
    return current && String(current.id) === session.id ? current : session.note
  }

  async function save(session: Session, snapshot: EditableNoteSnapshot, write?: SaveNote) {
    if (!write) return snapshot
    if (session.readonly) throw new Error('当前笔记只读')
    let source = currentSource(session)
    let baseline = session.autoSave.getBaselineSnapshot()
    let candidate = cloneEditableNoteSnapshot(snapshot)
    let retainLocal = false

    for (let attempt = 0; attempt <= conflictRetryLimit; attempt += 1) {
      const patch = buildEditableNotePatch(candidate, baseline)
      if (!Object.keys(patch).length) return candidate
      const edited = applyEditableNoteSnapshot(source, candidate)
      const result = await write(edited, patch, buildEditableNoteExpectedFields(patch, baseline))
      if (!isEditableNoteSaveConflict(result)) {
        const saved = result ? options.normalize(result) : null
        const canonical = createEditableNoteSnapshot(saved ?? edited) ?? candidate
        if (isCurrent(session)) {
          const latest = options.getSnapshot() ?? session.autoSave.getLatestSnapshot()
          apply(session, latest && !areEditableNoteSnapshotsEqual(latest, snapshot) ? latest : canonical, saved)
          options.onSaved()
        }
        return canonical
      }

      const serverNote = options.normalize(result.latestNote)
      const server = createEditableNoteSnapshot(serverNote)
      if (!server) throw new Error('无法读取服务器最新版本')
      const merge = mergeEditableNoteDraft(candidate, baseline, server)
      const fields = merge.conflictingFields.filter(field => conflictFields.has(field))
      if (!isCurrent(session)) throw new Error('笔记已切换，冲突编辑仍在本地草稿中')
      if (fields.length && !retainLocal) {
        session.choosingSaveConflict = true
        let keep: boolean
        try {
          keep = await options.chooseConflict({ kind: 'save', server, fields, draft: {
            updatedAt: Date.now(), snapshot: cloneEditableNoteSnapshot(candidate),
            baselineSnapshot: baseline ? cloneEditableNoteSnapshot(baseline) : null, hasConflict: true,
          } })
        } finally { session.choosingSaveConflict = false }
        if (!isCurrent(session)) throw new Error('笔记已切换，冲突编辑仍在本地草稿中')
        if (!keep) {
          apply(session, server, serverNote)
          options.onServerChosen()
          return server
        }
        retainLocal = true
      }

      candidate = merge.mergedSnapshot
      baseline = server
      source = serverNote
      const live = options.getSnapshot()
      if (!live || areEditableNoteSnapshotsEqual(live, snapshot)) {
        apply(session, candidate, serverNote)
        options.onDraft(applyEditableNoteSnapshot(serverNote, candidate))
      }
    }
    throw new Error('当前修改暂未同步，系统将继续重试')
  }

  function open(note: NoteNode, key: string | null, binding: ReceiveOptions) {
    const readOnly = Boolean(binding.readonly || note.can_edit === false)
    const autoSave = createAutoSave<EditableNoteSnapshot>({
      debounceMs: NOTE_CONTENT_SAVE_DELAY_MS,
      retryDelayMs: 1500,
      maxRetryDelayMs: 30000,
      equals: areEditableNoteSnapshotsEqual,
      storageKey: () => session.ownsDraft ? key : null,
      beforePageHideSave: () => { if (isCurrent(session) && !session.readonly) options.captureBody() },
      save: snapshot => save(session, snapshot, binding.save),
      onError: error => { if (isCurrent(session)) options.onError(error) },
      saveOnPageHide: (snapshot, baseline) => {
        if (!binding.keepalive || session.readonly) return
        const patch = buildEditableNotePatch(snapshot, baseline)
        if (Object.keys(patch).length) {
          binding.keepalive(applyEditableNoteSnapshot(currentSource(session), snapshot), patch, buildEditableNoteExpectedFields(patch, baseline))
        }
      },
    }, { statusChanged: notifyDirty })
    const session: Session = { id: String(note.id), key, note, readonly: readOnly, autoSave, recovery: null,
      choosingSaveConflict: false, ownsDraft: true }
    autoSave.start()
    return session
  }

  function retire(session: Session, flush: boolean) {
    session.autoSave.dispose({ flush })
    // A response may settle after reopening the same document. Its old controller
    // cannot clear or replace the newer session's draft on the same storage key.
    session.ownsDraft = false
  }

  async function restore(session: Session, draft: AutoSaveDraftCandidate<EditableNoteSnapshot>, server: EditableNoteSnapshot) {
    const merge = mergeEditableNoteDraft(draft.snapshot, draft.baselineSnapshot, server)
    if (!merge.localChangedFields.length) {
      loadClean(session, server)
      return
    }
    if (!merge.conflictingFields.length) {
      loadClean(session, server)
      apply(session, merge.mergedSnapshot)
      session.autoSave.markDirty(merge.mergedSnapshot)
      return
    }

    const recovery = { serverNote: session.note }
    session.recovery = recovery
    try {
      const keep = await options.chooseConflict({ kind: 'restore', draft, server, fields: merge.conflictingFields })
      if (!isCurrent(session) || session.recovery !== recovery) return
      const latest = createEditableNoteSnapshot(recovery.serverNote) ?? server
      const clean = loadClean(session, latest)
      if (!keep) {
        apply(session, clean, recovery.serverNote)
        return
      }
      const rebased = mergeEditableNoteDraft(draft.snapshot, draft.baselineSnapshot, latest).mergedSnapshot
      apply(session, rebased, recovery.serverNote)
      session.autoSave.markDirty(rebased)
    } finally {
      if (session.recovery === recovery) session.recovery = null
    }
  }

  async function receive(value: NoteNode | undefined, binding: ReceiveOptions = {}) {
    if (disposed) return
    const note = value && options.normalize(value)
    const server = note ? createEditableNoteSnapshot(note) : null
    if (note && !server) return
    const id = note ? String(note.id) : null
    const legacy = note ? binding.draftStorageKey ?? buildNoteDraftStorageKey(note.id, note.title) : null
    const key = buildScopedNoteDraftStorageKey(legacy, getSaveClientInstanceId())
    const readonly = Boolean(binding.readonly || note?.can_edit === false)
    const old = active
    const switching = old && (old.id !== id || old.key !== key || old.readonly !== readonly)
    const blockedOutgoingWrite = switching && old.id === id && (readonly || old.key !== key)
    if (switching && !blockedOutgoingWrite && !old.readonly && isCurrent(old)) options.captureBody()
    const version = ++receiveVersion
    requestedId = id
    requestedKey = key
    requestedReadonly = readonly

    if (switching) {
      if (!blockedOutgoingWrite && !old.choosingSaveConflict && old.autoSave.hasUnsavedChanges()) await old.autoSave.flush()
      if (disposed || version !== receiveVersion) return
      retire(old, false)
      active = undefined
    }
    if (!note || !server) {
      options.onSwitch()
      notifyDirty()
      return
    }
    moveLegacyDraft(legacy, key)

    if (active) {
      if (active.recovery) {
        active.recovery.serverNote = note
        apply(active, server, note)
        return
      }
      if (active.autoSave.hasUnsavedChanges()) {
        const live = options.getSnapshot() ?? active.autoSave.getLatestSnapshot()
        if (live) apply(active, live, { ...currentSource(active), ...note })
        return
      }
      const clean = active.readonly ? active.autoSave.loadSnapshot(server) : active.autoSave.loadSnapshot(server, { draftStrategy: 'discard' })
      apply(active, clean.snapshot ?? server, note)
      options.onCleanLoad()
      return
    }

    const session = open(note, key, binding)
    active = session
    options.onSwitch(note)
    const { pendingDraft, expiredDraft } = session.autoSave.loadSnapshot(server)
    apply(session, server, note)
    if (expiredDraft) options.onExpiredDraft()
    if (pendingDraft && !session.readonly) await restore(session, pendingDraft, server)
  }

  return {
    receive,
    markDirty(snapshot: EditableNoteSnapshot, changes?: { immediate?: boolean; delayMs?: number }) {
      if (!active || disposed || active.readonly || (requestedId === active.id && requestedReadonly) || snapshot.id !== active.id) return
      active.autoSave.markDirty(snapshot, changes)
    },
    loadClean(snapshot: EditableNoteSnapshot) {
      return active && isCurrent(active) && active.id === snapshot.id ? loadClean(active, snapshot) : snapshot
    },
    flush: () => active?.autoSave.flush() ?? Promise.resolve(true),
    hasUnsavedChanges: () => Boolean(active?.autoSave.hasUnsavedChanges()),
    getBaselineSnapshot: () => active?.autoSave.getBaselineSnapshot() ?? null,
    dispose() {
      if (disposed) return
      if (active && !active.readonly && isCurrent(active)) options.captureBody()
      disposed = true
      if (active) retire(active, !(requestedId === active.id && requestedReadonly))
      active = undefined
    },
  }
}
