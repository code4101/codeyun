import { createPinia, disposePinia, getActivePinia, setActivePinia } from 'pinia'
import { useNoteStore, type NoteNode, type NoteRef } from '@/api/notes'

/** Reuse ordinary note updates, including cross-tab synchronization. */
export async function updateCharacterNote(id: NoteRef, data: Partial<NoteNode>, signal: AbortSignal) {
  const previous = getActivePinia()
  const pinia = createPinia()
  try {
    let store: ReturnType<typeof useNoteStore>
    try {
      store = useNoteStore(pinia)
    } finally {
      setActivePinia(previous)
    }
    return await store.updateNote(id, data, { signal, silent: true, throwOnError: true })
  } finally {
    disposePinia(pinia)
  }
}
