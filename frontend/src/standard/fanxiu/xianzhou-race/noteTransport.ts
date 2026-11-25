import { createNoteRepository, type NoteNode, type NoteRef } from '@/api/noteRepository'

/** Reuse ordinary note updates, including cross-tab synchronization. */
export async function updateCharacterNote(id: NoteRef, data: Partial<NoteNode>, signal: AbortSignal) {
  const store = createNoteRepository()
  try {
    return await store.updateNote(id, data, { signal, silent: true, throwOnError: true })
  } finally {
    store.dispose()
  }
}
