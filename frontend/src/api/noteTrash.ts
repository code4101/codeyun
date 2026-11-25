import api from '@/api'
import type { NoteNode, NoteRef } from './noteModel'

type DeletedNote = Pick<NoteNode, 'id' | 'title' | 'deleted_at' | 'note_form'>

const restorations = new Set<(note: NoteNode) => void>()

export async function fetchDeletedNotes(signal?: AbortSignal) {
  const { data } = await api.get<DeletedNote[]>('/notes/trash', { signal })
  return Array.isArray(data) ? data : []
}

export async function restoreNoteResource(id: NoteRef, signal?: AbortSignal) {
  const { data } = await api.post<NoteNode>(`/notes/${encodeURIComponent(String(id).trim())}/restore`, undefined, { signal })
  return data
}

export async function deleteNoteResource(id: NoteRef, signal?: AbortSignal) {
  await api.delete(`/notes/${encodeURIComponent(String(id).trim())}`, { signal })
}

/** A legacy workspace mounted earlier in this document can update its cached note. */
export function notifyNoteRestored(note: NoteNode) {
  for (const listener of restorations) listener(note)
}

export function subscribeToNoteRestorations(listener: (note: NoteNode) => void) {
  restorations.add(listener)
  return () => { restorations.delete(listener) }
}
