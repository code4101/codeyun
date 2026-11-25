import api from '@/api'
import { normalizeNote, type NoteNode, type NoteRef } from './noteModel'

export async function requestNoteClassification(id: NoteRef, signal?: AbortSignal) {
  // The authenticated endpoint resolves the account's taxonomy model and credentials.
  const { data } = await api.post<{ note: unknown; summary?: string }>(
    `/notes/${encodeURIComponent(id)}/ai-categorize`, {}, { signal },
  )
  return { note: normalizeNote(data.note), summary: data.summary || '' }
}

/** The classification endpoint returns a legacy note projection without document ACL. */
export function applyNoteClassification(current: NoteNode, classified: NoteNode): NoteNode {
  if (current.updated_at > classified.updated_at) return current
  const {
    node_type, note_types, note_categories, primary_category, note_form,
    note_kind, note_scene, version, updated_at, history,
  } = classified
  return {
    ...current, node_type, note_types, note_categories, primary_category, note_form,
    note_kind, note_scene, version, updated_at, history,
  }
}
