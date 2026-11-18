/** Bounded per-account browser cache; stale data may render while revalidating. */
export function createCalendarDataCache<T extends { cachedAt: number }>(key: string, options: {
  storage?: Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;
  now?: () => number; maxEntries?: number; maxBytes?: number; maxAgeMs?: number;
} = {}) {
  const storage = options.storage ?? globalThis.sessionStorage;
  const now = options.now ?? Date.now;
  const maxEntries = options.maxEntries ?? 8, maxBytes = options.maxBytes ?? 2_000_000;
  const maxAge = options.maxAgeMs ?? 24 * 60 * 60 * 1000;
  const entries = new Map<string, T>();
  const valid = (v: T) => v && Number.isFinite(v.cachedAt) && now() - v.cachedAt >= 0 && now() - v.cachedAt <= maxAge;
  const persist = () => {
    for (const [k, v] of entries) if (!valid(v)) entries.delete(k);
    while (entries.size > maxEntries) entries.delete(entries.keys().next().value!);
    let text = JSON.stringify([...entries]);
    while (text.length * 2 > maxBytes && entries.size) {
      entries.delete(entries.keys().next().value!); text = JSON.stringify([...entries]);
    }
    try { if (entries.size) storage.setItem(key, text); else storage.removeItem(key); } catch { /* Memory remains usable. */ }
  };
  try {
    const saved = JSON.parse(storage.getItem(key) || '[]');
    if (Array.isArray(saved)) for (const pair of saved) if (Array.isArray(pair) && typeof pair[0] === 'string' && valid(pair[1])) entries.set(pair[0], pair[1]);
    persist();
  } catch { /* Invalid/blocked storage is a cache miss. */ }
  return {
    get(k: string) { const v = entries.get(k); if (!v) return;
      if (!valid(v)) { entries.delete(k); persist(); return; }
      entries.delete(k); entries.set(k, v); return v;
    },
    set(k: string, v: T) { if (JSON.stringify([[k, v]]).length * 2 > maxBytes) return; entries.delete(k); entries.set(k, v); persist(); },
    clear() { entries.clear(); persist(); },
  };
}
