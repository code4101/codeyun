import type { NoteKey } from '@/api/noteModel';
import { jwtDecode } from 'jwt-decode';

export interface TabState {
  id: string;
  label: string;
  type: 'galaxy' | 'calendar' | 'list' | 'planet' | 'timeline';
  data?: { noteId: NoteKey; mode?: 'planetary' | 'satellite' };
  closable: boolean;
}

/** Stable UI-storage namespace before the async profile arrives; not an auth decision. */
export function noteWorkspaceOwner(userId: number | undefined, token: string | null): string {
  if (userId !== undefined) return String(userId);
  try {
    const sub = jwtDecode<{ sub?: unknown }>(token || '').sub;
    return typeof sub === 'string' && /^\d+$/.test(sub) ? sub : 'local';
  } catch { return 'local'; }
}
export const noteWorkspaceStorageKey = (owner: string) => `codeyun.notes.workspace-tabs.v1:${owner}`;

/** Available entry points are a catalog, independent of the user's open tabs. */
export const NOTE_VIEW_CATALOG: readonly TabState[] = [
  { id: 'calendar', label: '日历', type: 'calendar', closable: true },
  { id: 'timeline', label: '时间轴', type: 'timeline', closable: true },
  { id: 'galaxy', label: '星系', type: 'galaxy', closable: true },
  { id: 'list', label: '列表', type: 'list', closable: true },
];
export function getPresetNoteView(id: string): TabState | undefined {
  const view = NOTE_VIEW_CATALOG.find(item => item.id === id);
  return view ? { ...view } : undefined;
}
export interface NoteWorkspaceTabs { tabs: TabState[]; activeTabId: string }

/** An explicitly saved empty workspace stays empty. Invalid storage gets one starter view. */
export function restoreNoteWorkspaceTabs(value: unknown, initialViewId = 'calendar'): NoteWorkspaceTabs {
  const fallback = () => {
    const view = getPresetNoteView(initialViewId) ?? getPresetNoteView('calendar')!;
    return { tabs: [view], activeTabId: view.id };
  };
  if (!value || typeof value !== 'object') return fallback();
  const saved = value as Record<string, unknown>;
  if (saved.version !== 1 || !Array.isArray(saved.tabs)) return fallback();
  const tabs: TabState[] = [];
  const seen = new Set<string>();
  for (const item of saved.tabs) {
    if (!item || typeof item !== 'object' || typeof item.id !== 'string' || !item.id || seen.has(item.id)) continue;
    const preset = getPresetNoteView(item.id);
    let tab: TabState;
    if (preset) tab = preset;
    else {
      if (item.type !== 'planet' || !item.data || typeof item.data.noteId !== 'string' || !item.data.noteId) continue;
      tab = { id: item.id, label: typeof item.label === 'string' ? item.label : '节点图', type: 'planet', closable: true,
        data: { noteId: item.data.noteId, mode: item.data.mode === 'satellite' ? 'satellite' : 'planetary' } };
    }
    seen.add(tab.id); tabs.push(tab);
  }
  return { tabs, activeTabId: tabs.some(tab => tab.id === saved.activeTabId) ? saved.activeTabId as string : tabs[0]?.id ?? '' };
}

type WorkspaceListener = (closedTabId?: string) => void;

/** The workspace owns tabs and their persisted order. Views own their query sessions. */
export function createNoteWorkspaceState(storage?: Pick<Storage, 'getItem' | 'setItem'>) {
  let snapshot = restoreNoteWorkspaceTabs(null);
  let storageKey: string | undefined;
  const listeners = new Set<WorkspaceListener>();

  function publish(next: NoteWorkspaceTabs, closedTabId?: string) {
    snapshot = next;
    if (storageKey) {
      try {
        (storage ?? globalThis.localStorage).setItem(storageKey, JSON.stringify({ version: 1, ...next }));
      } catch { /* Browser storage is optional. */ }
    }
    for (const listener of [...listeners]) listener(closedTabId);
  }

  function restore(key: string, initialViewId = 'calendar') {
    if (key === storageKey) return;
    let saved: unknown;
    try { saved = JSON.parse((storage ?? globalThis.localStorage).getItem(key) || 'null'); } catch { /* Invalid or unavailable storage. */ }
    storageKey = key;
    publish(restoreNoteWorkspaceTabs(saved, initialViewId));
  }

  function open(tab: TabState) {
    const { tabs, activeTabId } = snapshot;
    const existing = tabs.find(item => item.id === tab.id);
    const data = tab.data;
    if (existing) {
      if (tab.id === activeTabId && !data) return;
      const next = data ? tabs.map(item => item.id === tab.id ? { ...item, data: { ...data } } : item) : tabs;
      publish({ tabs: next, activeTabId: tab.id });
    } else {
      publish({ tabs: [...tabs, { ...tab, ...(data && { data: { ...data } }) }], activeTabId: tab.id });
    }
  }

  function activate(id: string) {
    if (snapshot.tabs.some(tab => tab.id === id)) {
      if (snapshot.activeTabId !== id) publish({ ...snapshot, activeTabId: id });
      return;
    }
    const preset = getPresetNoteView(id);
    if (preset) open(preset);
  }

  function close(id: string) {
    const { tabs, activeTabId } = snapshot;
    const index = tabs.findIndex(tab => tab.id === id);
    if (!tabs[index]?.closable) return;
    const next = tabs.filter(tab => tab.id !== id);
    publish({ tabs: next, activeTabId: activeTabId === id ? (next[index] ?? next[index - 1])?.id ?? '' : activeTabId }, id);
  }

  function move(id: string, before: string) {
    const { tabs } = snapshot;
    const tab = tabs.find(item => item.id === id);
    if (!tab || id === before || !tabs.some(item => item.id === before)) return;
    const next = tabs.filter(item => item.id !== id);
    next.splice(next.findIndex(item => item.id === before), 0, tab);
    if (next.some((item, index) => item !== tabs[index])) publish({ ...snapshot, tabs: next });
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: WorkspaceListener) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
    isRestored: () => storageKey !== undefined,
    restore, open, activate, close, move,
  };
}

export type NoteWorkspaceState = ReturnType<typeof createNoteWorkspaceState>;
