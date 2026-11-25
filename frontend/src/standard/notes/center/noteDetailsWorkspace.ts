import { inject, onScopeDispose, provide, shallowRef, watch, type InjectionKey, type Ref } from 'vue'
import { createNoteDetailsState, type NoteDetailsSource, type NoteDetailsState } from './noteDetailsState.ts'

const hostKey: InjectionKey<NoteDetailsState> = Symbol('note-details-workspace')
type VueDetailsSource = Pick<NoteDetailsSource, 'update' | 'remove' | 'create'> & { noteId: Ref<string> }

export function provideNoteDetailsWorkspace(activeTabId: Ref<string>, toggle: (open: boolean, exclusive?: boolean) => void,
  preferences?: Parameters<typeof createNoteDetailsState>[0], state = createNoteDetailsState(preferences),
) {
  state.activate(activeTabId.value, false)
  const source = shallowRef(state.getSnapshot())
  const stop = state.subscribe(() => { source.value = state.getSnapshot() })
  const removeOpenListener = state.onOpen(exclusive => toggle(true, exclusive))
  watch(activeTabId, id => state.activate(id), { flush: 'sync' })
  provide(hostKey, state)
  onScopeDispose(() => {
    stop()
    removeOpenListener()
    source.value = { noteId: '' }
  })
  return source
}

/** Legacy Vue views expose their selected ref to the same controller used by React. */
export function useNoteDetailsSource(tabId: string, { noteId, ...actions }: VueDetailsSource) {
  const host = inject(hostKey)
  if (!host) throw new Error('Note views must be mounted inside NoteWorkspaceDock')
  onScopeDispose(host.register(tabId, {
    ...actions,
    getNoteId: () => noteId.value,
    setNoteId: value => { noteId.value = value },
    subscribe: listener => watch(noteId, listener, { flush: 'sync' }),
  }))
  return {
    open: () => host.open(tabId),
    select: (id: string, additive = false) => host.select(tabId, id, additive),
  }
}
