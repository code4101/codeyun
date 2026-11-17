import { customRef, type Ref } from 'vue';

type PreferenceStorage = Pick<Storage, 'getItem' | 'setItem'>;

/** One shared ref per key; persistence outlives the first editor's component scope. */
export function createUiBooleanPreferences(storage: PreferenceStorage) {
  const values = new Map<string, Ref<boolean>>();
  return (key: string, fallback = false): Ref<boolean> => {
    const existing = values.get(key);
    if (existing) return existing;
    let current = fallback;
    try {
      const saved = storage.getItem(key);
      if (saved === '1' || saved === '0') current = saved === '1';
    } catch { /* Storage is optional. */ }
    const value = customRef<boolean>((track, trigger) => ({
      get() { track(); return current; },
      set(next) {
        if (next === current) return;
        current = next;
        try { storage.setItem(key, next ? '1' : '0'); } catch { /* Keep the in-memory preference. */ }
        trigger();
      },
    }));
    values.set(key, value);
    return value;
  };
}

export const useUiBooleanPreference = createUiBooleanPreferences({
  getItem: key => globalThis.localStorage.getItem(key),
  setItem: (key, value) => globalThis.localStorage.setItem(key, value),
});
