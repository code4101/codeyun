import { defineStore } from 'pinia'
import { computed, hasInjectionContext, inject, onScopeDispose, reactive, type InjectionKey } from 'vue'
import { ElMessage } from 'element-plus'
import { createNoteRepository, type NoteRepository } from './noteRepository'

export * from './noteRepository'

export const noteRepositoryKey: InjectionKey<NoteRepository> = Symbol('note-repository')

export function createVueNoteRepository() {
  return createNoteRepository({
    observe: state => reactive(state) as typeof state,
    onError: message => { ElMessage.error(message) },
  })
}

const usePiniaNoteStore = defineStore('notes', () => {
  const repo = createVueNoteRepository()
  onScopeDispose(repo.dispose)
  return {
    ...repo,
    loading: computed(() => repo.loading),
    noteRevision: computed(() => repo.noteRevision),
    edgeRevision: computed(() => repo.edgeRevision),
    tabs: computed(() => repo.tabs),
    activeTabId: computed(() => repo.activeTabId),
    tabSessions: computed(() => repo.tabSessions),
  }
})

/** Existing Vue views share their host's repository. Older hosts keep their Pinia scope. */
export function useNoteStore(): NoteRepository {
  return (hasInjectionContext() ? inject(noteRepositoryKey, undefined) : undefined) ?? usePiniaNoteStore()
}
