import type { TabState } from '@/api/notes';
import { jwtDecode } from 'jwt-decode';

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
