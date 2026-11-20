/** Persistence session for one independent document (/api/note-docs/{id}).
 *
 * SharedNoteEditor owns editing state: drafts, autosave, page-hide keepalive and
 * conflict merging. This session supplies its save callbacks and the live
 * resource channel, so the standalone /doc page and embedded hosts (e.g. a
 * pgraph node panel) share one save contract. Own saves are recognised by
 * mutation ID, so two editors of the same document in one tab still refresh
 * each other. */
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { type NoteDocUpdatePayload, type NoteNode, noteKey, useNoteStore } from '@/api/notes'
import type { EditableNoteExpectedFields, EditableNoteFieldName, EditableNotePatch } from '@/features/notes/noteAutoSave'
import { putJsonKeepalive } from '@/utils/keepaliveRequest'
import { createSaveMutationId, getSaveClientInstanceId } from '@/utils/saveMutationIdentity'

export interface NoteDocSessionOptions {
  /** Latest note known to the host; supplies the version that saves are based on. */
  current: () => NoteNode | null
  /** Reload the document from the server (after a remote change or reconnect). */
  reload: (noteRef: string) => Promise<void> | void
  /** Adopt the server's canonical note after a successful save. */
  saved?: (note: NoteNode) => void
}

const MAX_OWN_MUTATIONS = 64

export function useNoteDocSession(options: NoteDocSessionOptions) {
  const noteStore = useNoteStore()
  const ownMutations: string[] = []
  let saveInFlight = false
  let localDirty = false
  let socket: WebSocket | null = null
  let socketRef = ''
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null
  let reconnectAttempt = 0

  const mutationId = () => {
    const id = createSaveMutationId()
    ownMutations.push(id)
    if (ownMutations.length > MAX_OWN_MUTATIONS) ownMutations.shift()
    return id
  }
  const payloadFor = (note: NoteNode, patch: EditableNotePatch, expectedFields: EditableNoteExpectedFields) => ({
    ...((Object.keys(patch).length ? patch : note) as NoteDocUpdatePayload),
    base_version: Number(note.version || options.current()?.version || 1),
    expected_fields: expectedFields,
    mutation_id: mutationId(),
    client_instance_id: getSaveClientInstanceId(),
  })

  /** SharedNoteEditor onSave: field-level conflicts come back for its merge UI. */
  async function save(note: NoteNode, patch: EditableNotePatch = {}, expectedFields: EditableNoteExpectedFields = {}) {
    saveInFlight = true
    try {
      const updatedNote = await noteStore.updateNoteDocDetail(noteKey(note.id), payloadFor(note, patch, expectedFields))
      if (!updatedNote) throw new Error('保存文档失败')
      options.saved?.(updatedNote)
      return updatedNote
    } catch (error) {
      if (axios.isAxiosError(error) && error.response?.status === 409) {
        const latestNote = await noteStore.fetchNoteDocDetail(noteKey(note.id))
        if (latestNote) {
          return {
            kind: 'conflict' as const,
            latestNote,
            conflictingFields: (error.response.data?.detail?.conflicting_fields || []) as EditableNoteFieldName[],
          }
        }
      }
      throw error
    } finally {
      saveInFlight = false
    }
  }

  /** SharedNoteEditor onSaveKeepalive: survives navigation and reloads. */
  function saveKeepalive(note: NoteNode, patch: EditableNotePatch = {}, expectedFields: EditableNoteExpectedFields = {}) {
    const payload = payloadFor(note, patch, expectedFields)
    // Same wire contract as updateNoteDoc: start_at (and its expected value) in seconds.
    if (typeof payload.start_at === 'number' && payload.start_at > 10000000000) payload.start_at /= 1000
    const expectedStart = payload.expected_fields?.start_at
    if (typeof expectedStart === 'number' && expectedStart > 10000000000) {
      payload.expected_fields = { ...payload.expected_fields, start_at: expectedStart / 1000 }
    }
    putJsonKeepalive(`/api/note-docs/${encodeURIComponent(noteKey(note.id))}`, payload)
  }

  function setDirty(dirty: boolean) { localDirty = dirty }

  function clearReconnect() {
    if (reconnectTimer) clearTimeout(reconnectTimer)
    reconnectTimer = null
  }
  function disconnect() {
    socketRef = ''
    clearReconnect()
    if (!socket) return
    socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null
    socket.close()
    socket = null
  }
  /** Follow remote versions of `noteRef`; unsaved local edits are never replaced. */
  function connect(noteRef: string, connectOptions: { reconnect?: boolean } = {}) {
    disconnect()
    if (typeof window === 'undefined' || !noteRef) return
    socketRef = noteRef
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const current = new WebSocket(`${protocol}//${window.location.host}/api/note-docs/ws/resources/note/${encodeURIComponent(noteRef)}`)
    socket = current
    current.onopen = () => {
      if (socket !== current) return
      reconnectAttempt = 0
      if (connectOptions.reconnect && !saveInFlight && !localDirty) void options.reload(noteRef)
    }
    current.onmessage = (event) => {
      if (socket !== current) return
      let message: Record<string, unknown>
      try { message = JSON.parse(String(event.data || '{}')) } catch { return }
      if (message.type !== 'resource-updated' || message.resource_type !== 'note') return
      if (typeof message.mutation_id === 'string' && ownMutations.includes(message.mutation_id)) return
      if (Number(message.version || 0) <= Number(options.current()?.version || 1) || saveInFlight) return
      if (localDirty) { ElMessage.info('文档数据有新版本，本次编辑将在保存时自动合并'); return }
      void options.reload(noteRef)
    }
    current.onerror = () => current.close()
    current.onclose = () => {
      if (socket !== current) return
      socket = null
      if (socketRef !== noteRef) return
      const delay = Math.min(30_000, 1000 * (2 ** Math.min(reconnectAttempt, 5)))
      reconnectAttempt += 1
      clearReconnect()
      reconnectTimer = setTimeout(() => { if (socketRef === noteRef) connect(noteRef, { reconnect: true }) }, delay)
    }
  }

  return { save, saveKeepalive, setDirty, connect, disconnect, isSaving: () => saveInFlight }
}
