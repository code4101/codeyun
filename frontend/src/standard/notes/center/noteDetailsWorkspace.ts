import { computed, inject, onScopeDispose, provide, shallowReactive, watch, type InjectionKey, type Ref } from 'vue';
import type { NoteNode } from '@/api/notes';

/** Views own selection and business callbacks; the workspace owns its one body tool. */
export interface NoteDetailsSource {
  noteId: Ref<string>;
  update?: (note: NoteNode) => void;
  remove?: (id: string) => void;
  create?: (note: NoteNode) => void;
}
interface NoteDetailsHost {
  register: (tabId: string, source: NoteDetailsSource) => () => void;
  open: (tabId: string) => void;
}
const hostKey: InjectionKey<NoteDetailsHost> = Symbol('note-details-workspace');

export function provideNoteDetailsWorkspace(activeTabId: Ref<string>, toggle: (open: boolean) => void) {
  const sources = shallowReactive(new Map<string, NoteDetailsSource>());
  const source = computed(() => sources.get(activeTabId.value));
  provide(hostKey, {
    register(tabId, value) {
      sources.set(tabId, value);
      return () => { if (sources.get(tabId) === value) sources.delete(tabId); };
    },
    open(tabId) { if (tabId === activeTabId.value) toggle(true); },
  });
  // A hidden view must never hijack the active tab's tool. Manual closure stays
  // closed until another selection, tab activation, or an explicit repeat click.
  watch([activeTabId, () => source.value?.noteId.value ?? ''], ([, id]) => toggle(Boolean(id)), { immediate: true });
  return source;
}

export function useNoteDetailsSource(tabId: string, source: NoteDetailsSource) {
  const host = inject(hostKey);
  if (!host) throw new Error('Note views must be mounted inside NoteWorkspaceDock');
  onScopeDispose(host.register(tabId, source));
  return { open: () => host.open(tabId) };
}
