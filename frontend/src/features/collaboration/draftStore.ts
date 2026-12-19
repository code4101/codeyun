/** Recovery drafts in localStorage, one per tab: `${draftKey}#${tabId}` holds `{ ...draft, savedAt }`
 * and `${draftKey}#${tabId}@alive` the tab's last heartbeat. A tab without its own draft adopts
 * the newest draft a closed tab of the same graph left behind (and removes it), so two open tabs
 * never overwrite each other. Drafts older than a week are dropped on start. */
import { createUuid } from '@/utils/randomId';

export const DRAFT_TTL_MS = 7 * 24 * 3600 * 1000, TAB_ALIVE_MS = 90_000;
const TAB_KEY = 'codeyun.collaboration.tab';

export function tabId(session: Storage) {
  let id = session.getItem(TAB_KEY);
  if (!id) { id = createUuid(); session.setItem(TAB_KEY, id); }
  return id;
}

export function createDraftStore(draftKey: string, tab: string, local: Storage, now = () => Date.now()) {
  const own = `${draftKey}#${tab}`, alive = (key: string) => `${key}@alive`;
  const keys = () => Array.from({ length: local.length }, (_, index) => local.key(index)!).filter(Boolean);
  const parse = (key: string) => { try { return JSON.parse(local.getItem(key) || 'null'); } catch { return null; } };
  function sweep() {
    for (const key of keys()) {
      if (!key.includes('#') || key.endsWith('@alive')) continue;
      const value = parse(key);
      if (!value || !(now() - (value.savedAt ?? 0) < DRAFT_TTL_MS)) { local.removeItem(key); local.removeItem(alive(key)); }
    }
  }
  return {
    /** This tab's draft, else the newest one a closed tab of this graph left (moved to this tab). */
    read<T>(): T | undefined {
      sweep(); heartbeat();
      const mine = parse(own);
      if (mine) return mine;
      const orphans = keys().filter(key => key.startsWith(`${draftKey}#`) && !key.endsWith('@alive') && key !== own)
        .filter(key => !(now() - Number(local.getItem(alive(key)) || 0) < TAB_ALIVE_MS))
        .map(key => ({ key, value: parse(key) })).filter(item => item.value)
        .sort((a, b) => (b.value.savedAt ?? 0) - (a.value.savedAt ?? 0));
      if (!orphans.length) return undefined;
      const { key, value } = orphans[0];
      local.removeItem(key); local.removeItem(alive(key));
      local.setItem(own, JSON.stringify(value));
      return value;
    },
    write(draft: object) { local.setItem(own, JSON.stringify({ ...draft, savedAt: now() })); },
    remove() { local.removeItem(own); },
    heartbeat,
    /** The tab is closing: its draft becomes adoptable at once. */
    leave() { local.removeItem(alive(own)); },
  };
  function heartbeat() { local.setItem(alive(own), String(now())); }
}
