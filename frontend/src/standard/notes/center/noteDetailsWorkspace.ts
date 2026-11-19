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
  select: (tabId: string, id: string, additive: boolean) => void;
}
const hostKey: InjectionKey<NoteDetailsHost> = Symbol('note-details-workspace');

interface SelectionPreferences {
  storageKey: string;
  storage?: Pick<Storage, 'getItem' | 'setItem'>;
}

export function provideNoteDetailsWorkspace(activeTabId: Ref<string>, toggle: (open: boolean, exclusive?: boolean) => void,
                                            preferences?: SelectionPreferences) {
  const sources = shallowReactive(new Map<string, NoteDetailsSource>());
  const source = computed(() => sources.get(activeTabId.value));
  const read = (): Record<string, string> => {
    try {
      const storage = preferences?.storage ?? globalThis.localStorage;
      const value = preferences ? JSON.parse(storage.getItem(preferences.storageKey) || '{}') : {};
      if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
      return Object.fromEntries(Object.entries(value).filter(([, id]) => typeof id === 'string')) as Record<string, string>;
    } catch { return {}; }
  };
  const remember = (tabId: string, id: string) => {
    if (!preferences) return;
    try {
      const storage = preferences.storage ?? globalThis.localStorage;
      // Merge the current store: another tab or workspace may have saved meanwhile.
      storage.setItem(preferences.storageKey, JSON.stringify({ ...read(), [tabId]: id }));
    } catch { /* Optional browser storage must not block selection. */ }
  };
  let pendingActivation: string | undefined;
  let explicitSelection: NoteDetailsSource | undefined;
  watch(activeTabId, tabId => {
    pendingActivation = tabId;
    const next = sources.get(tabId);
    if (next) {
      pendingActivation = undefined;
      if (next.noteId.value) toggle(true);
    }
  }, { flush: 'sync' });
  provide(hostKey, {
    register(tabId, value) {
      // Hydration restores content only. Dock visibility already came from saved layout.
      // Do this before watching: a restored selection must not reopen a manually closed tool.
      if (!value.noteId.value) value.noteId.value = read()[tabId] || '';
      sources.set(tabId, value);
      if (value.noteId.value) remember(tabId, value.noteId.value);
      const stop = watch(value.noteId, id => {
        remember(tabId, id);
        if (tabId === activeTabId.value && id && explicitSelection !== value) toggle(true);
      }, { flush: 'sync' });
      if (pendingActivation === tabId && activeTabId.value === tabId) {
        pendingActivation = undefined;
        if (value.noteId.value) toggle(true);
      }
      return () => { stop(); if (sources.get(tabId) === value) sources.delete(tabId); };
    },
    open(tabId) { if (tabId === activeTabId.value) toggle(true); },
    select(tabId, id, additive) {
      const next = sources.get(tabId);
      if (tabId !== activeTabId.value || !next) return;
      explicitSelection = next;
      try { next.noteId.value = id; } finally { explicitSelection = undefined; }
      toggle(true, !additive);
    },
  });
  // Empty content and async view registration never close a user's open Tool.
  // Only an actual selection, tab activation, or repeat click may request opening it.
  return source;
}

export function useNoteDetailsSource(tabId: string, source: NoteDetailsSource) {
  const host = inject(hostKey);
  if (!host) throw new Error('Note views must be mounted inside NoteWorkspaceDock');
  onScopeDispose(host.register(tabId, source));
  return {
    open: () => host.open(tabId),
    select: (id: string, additive = false) => host.select(tabId, id, additive),
  };
}
