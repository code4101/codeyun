export type AutoSaveStatus = 'saved' | 'saving' | 'unsaved';

interface AutoSaveDraftPayload<T> {
  updatedAt: number;
  snapshot: T;
  baselineSnapshot: T | null;
}

export interface AutoSaveDraftCandidate<T> {
  updatedAt: number;
  snapshot: T;
  baselineSnapshot: T | null;
  hasConflict: boolean;
}

export interface AutoSaveOptions<T> {
  debounceMs?: number;
  draftTtlMs?: number;
  retryDelayMs?: number;
  maxRetryDelayMs?: number;
  clone?: (value: T) => T;
  equals: (left: T, right: T) => boolean;
  save: (snapshot: T) => Promise<T | void | null>;
  storageKey?: () => string | null;
  beforePageHideSave?: () => void;
  saveOnPageHide?: (snapshot: T, baselineSnapshot: T | null) => void;
  onError?: (error: unknown) => void;
}

const canUseLocalStorage = () => typeof window !== 'undefined' && typeof window.localStorage !== 'undefined';

const defaultClone = <T>(value: T): T => JSON.parse(JSON.stringify(value));

interface AutoSaveListener {
  statusChanged?: (status: AutoSaveStatus) => void;
  draftTimeChanged?: (timestamp: number | null) => void;
}

/** Snapshot autosave shared by editors in either frontend runtime. */
export const createAutoSave = <T>(options: AutoSaveOptions<T>, listener: AutoSaveListener = {}) => {
  const clone = options.clone ?? defaultClone<T>;
  const debounceMs = options.debounceMs ?? 2000;
  const draftTtlMs = options.draftTtlMs ?? 1000 * 60 * 60 * 24 * 7;
  const retryDelayMs = options.retryDelayMs ?? 1500;
  const maxRetryDelayMs = Math.max(retryDelayMs, options.maxRetryDelayMs ?? 30000);

  let saveStatus: AutoSaveStatus = 'saved';
  const setStatus = (status: AutoSaveStatus) => {
    saveStatus = status;
    listener.statusChanged?.(status);
  };

  let baselineSnapshot: T | null = null;
  let latestSnapshot: T | null = null;
  let changeVersion = 0;
  let savedVersion = 0;
  let saveTimer: ReturnType<typeof setTimeout> | null = null;
  let draftPersistTimer: ReturnType<typeof setTimeout> | null = null;
  let activeFlush: Promise<boolean> | null = null;
  let retryAttempt = 0;
  let keepaliveVersion = -1;
  let abandoned = false;

  const clearSaveTimer = () => {
    if (!saveTimer) return;
    clearTimeout(saveTimer);
    saveTimer = null;
  };

  const clearDraftPersistTimer = () => {
    if (!draftPersistTimer) return;
    clearTimeout(draftPersistTimer);
    draftPersistTimer = null;
  };

  const readDraft = (): AutoSaveDraftPayload<T> | null => {
    const key = options.storageKey?.();
    if (!key || !canUseLocalStorage()) return null;

    try {
      const raw = window.localStorage.getItem(key);
      if (!raw) return null;
      const parsed = JSON.parse(raw) as AutoSaveDraftPayload<T>;
      if (!parsed?.snapshot) return null;
      const updatedAt = typeof parsed.updatedAt === 'number' ? parsed.updatedAt : null;
      listener.draftTimeChanged?.(updatedAt);
      return {
        updatedAt: updatedAt ?? Date.now(),
        snapshot: clone(parsed.snapshot),
        baselineSnapshot: parsed.baselineSnapshot ? clone(parsed.baselineSnapshot) : null
      };
    } catch {
      return null;
    }
  };

  const persistDraft = (snapshot: T | null) => {
    const key = options.storageKey?.();
    if (!key || !canUseLocalStorage()) return;

    if (!snapshot) {
      window.localStorage.removeItem(key);
      listener.draftTimeChanged?.(null);
      return;
    }

    try {
      const payload: AutoSaveDraftPayload<T> = {
        updatedAt: Date.now(),
        snapshot: clone(snapshot),
        baselineSnapshot: baselineSnapshot ? clone(baselineSnapshot) : null
      };
      window.localStorage.setItem(key, JSON.stringify(payload));
      listener.draftTimeChanged?.(payload.updatedAt);
    } catch {
      // Ignore storage quota errors; autosave still works in memory.
    }
  };

  const clearDraft = () => persistDraft(null);

  const hasUnsavedChanges = () => {
    if (!latestSnapshot || !baselineSnapshot) return false;
    return Boolean(activeFlush && changeVersion !== savedVersion) || !options.equals(latestSnapshot, baselineSnapshot);
  };

  const getLatestSnapshot = () => latestSnapshot ? clone(latestSnapshot) : null;
  const getBaselineSnapshot = () => baselineSnapshot ? clone(baselineSnapshot) : null;

  const syncCleanState = (snapshot: T) => {
    baselineSnapshot = clone(snapshot);
    latestSnapshot = clone(snapshot);
    setStatus('saved');
    retryAttempt = 0;
    clearDraftPersistTimer();
    clearDraft();
  };

  const loadSnapshot = (
    snapshot: T | null,
    optionsOverride: { draftStrategy?: 'prompt' | 'auto' | 'discard' } = {}
  ) => {
    clearSaveTimer();
    clearDraftPersistTimer();
    setStatus('saved');
    changeVersion = 0;
    savedVersion = 0;

    if (!snapshot) {
      baselineSnapshot = null;
      latestSnapshot = null;
      clearDraft();
      return {
        snapshot: null as T | null,
        restored: false,
        draftUpdatedAt: null as number | null,
        pendingDraft: null as AutoSaveDraftCandidate<T> | null,
        expiredDraft: false
      };
    }

    baselineSnapshot = clone(snapshot);
    latestSnapshot = clone(snapshot);

    const draftPayload = readDraft();
    if (draftPayload) {
      const isExpired = Date.now() - draftPayload.updatedAt > draftTtlMs;
      if (isExpired) {
        clearDraft();
        return {
          snapshot: clone(latestSnapshot),
          restored: false,
          draftUpdatedAt: draftPayload.updatedAt,
          pendingDraft: null as AutoSaveDraftCandidate<T> | null,
          expiredDraft: true
        };
      }

      if (!options.equals(draftPayload.snapshot, baselineSnapshot)) {
        const pendingDraft: AutoSaveDraftCandidate<T> = {
          updatedAt: draftPayload.updatedAt,
          snapshot: clone(draftPayload.snapshot),
          baselineSnapshot: draftPayload.baselineSnapshot
            ? clone(draftPayload.baselineSnapshot)
            : null,
          hasConflict: draftPayload.baselineSnapshot
            ? !options.equals(draftPayload.baselineSnapshot, baselineSnapshot)
            : true
        };

        if (optionsOverride.draftStrategy === 'auto') {
          latestSnapshot = clone(pendingDraft.snapshot);
          changeVersion = 1;
          setStatus('unsaved');
          persistDraft(latestSnapshot);
          return {
            snapshot: clone(latestSnapshot),
            restored: true,
            draftUpdatedAt: pendingDraft.updatedAt,
            pendingDraft: null as AutoSaveDraftCandidate<T> | null,
            expiredDraft: false
          };
        }

        if (optionsOverride.draftStrategy === 'discard') {
          clearDraft();
          return {
            snapshot: clone(latestSnapshot),
            restored: false,
            draftUpdatedAt: pendingDraft.updatedAt,
            pendingDraft: null as AutoSaveDraftCandidate<T> | null,
            expiredDraft: false
          };
        }

        return {
          snapshot: clone(latestSnapshot),
          restored: false,
          draftUpdatedAt: pendingDraft.updatedAt,
          pendingDraft,
          expiredDraft: false
        };
      }
    }

    clearDraft();
    return {
      snapshot: clone(latestSnapshot),
      restored: false,
      draftUpdatedAt: null as number | null,
      pendingDraft: null as AutoSaveDraftCandidate<T> | null,
      expiredDraft: false
    };
  };

  const restoreDraft = (snapshot: T) => {
    latestSnapshot = clone(snapshot);
    changeVersion = Math.max(changeVersion + 1, 1);
    setStatus('unsaved');
    persistDraft(latestSnapshot);
  };

  const scheduleDraftPersist = (delayMs: number) => {
    clearDraftPersistTimer();

    if (!latestSnapshot) {
      clearDraft();
      return;
    }

    if (baselineSnapshot && !hasUnsavedChanges()) {
      clearDraft();
      return;
    }

    draftPersistTimer = setTimeout(() => {
      if (!latestSnapshot) {
        clearDraft();
        return;
      }
      if (baselineSnapshot && !hasUnsavedChanges()) {
        clearDraft();
        return;
      }
      persistDraft(latestSnapshot);
    }, Math.max(0, delayMs));
  };

  const markDirty = (snapshot: T | null, markOptions: { immediate?: boolean; delayMs?: number } = {}) => {
    clearSaveTimer();

    if (!snapshot) {
      latestSnapshot = null;
      setStatus('saved');
      clearDraftPersistTimer();
      clearDraft();
      return;
    }

    latestSnapshot = snapshot;

    if (!activeFlush && baselineSnapshot && options.equals(latestSnapshot, baselineSnapshot)) {
      setStatus('saved');
      clearDraftPersistTimer();
      clearDraft();
      return;
    }

    changeVersion += 1;
    retryAttempt = 0;
    setStatus('unsaved');

    const delayMs = markOptions.immediate ? 0 : Math.max(0, markOptions.delayMs ?? debounceMs);
    // The debounce controls server traffic, not durability. Persist the latest
    // edit synchronously so a refresh/crash immediately after input can recover
    // it even when the server request has not started yet.
    clearDraftPersistTimer();
    persistDraft(latestSnapshot);
    saveTimer = setTimeout(() => {
      void flush();
    }, delayMs);
  };

  const flush = async () => {
    clearSaveTimer();

    if (!latestSnapshot) return true;
    if (activeFlush) {
      await activeFlush;
      return Boolean(latestSnapshot && baselineSnapshot && options.equals(latestSnapshot, baselineSnapshot));
    }
    if (baselineSnapshot && options.equals(latestSnapshot, baselineSnapshot)) {
      setStatus('saved');
      clearDraft();
      return true;
    }

    activeFlush = (async () => {
      while (!abandoned && latestSnapshot && (!baselineSnapshot || !options.equals(latestSnapshot, baselineSnapshot))) {
        const snapshotToSave = clone(latestSnapshot);
        const versionToSave = changeVersion;
        setStatus('saving');

        try {
          const savedSnapshot = await options.save(snapshotToSave);
          const canonicalSnapshot = clone((savedSnapshot ?? snapshotToSave) as T);
          baselineSnapshot = canonicalSnapshot;
          savedVersion = Math.max(savedVersion, versionToSave);

          if (versionToSave === changeVersion) {
            syncCleanState(canonicalSnapshot);
            break;
          }

          setStatus('unsaved');
          scheduleDraftPersist(0);
        } catch (error) {
          setStatus('unsaved');
          scheduleDraftPersist(0);
          if (retryAttempt === 0) options.onError?.(error);
          if (retryDelayMs >= 0 && !abandoned) {
            const retryInMs = Math.min(maxRetryDelayMs, retryDelayMs * (2 ** retryAttempt));
            retryAttempt += 1;
            clearSaveTimer();
            saveTimer = setTimeout(() => {
              void flush();
            }, retryInMs);
          }
          return false;
        }
      }

      return !!latestSnapshot && !!baselineSnapshot && options.equals(latestSnapshot, baselineSnapshot);
    })();

    try {
      return await activeFlush;
    } finally {
      activeFlush = null;
    }
  };

  const persistCurrentDraft = () => {
    clearDraftPersistTimer();
    if (!latestSnapshot) return;
    if (baselineSnapshot && !hasUnsavedChanges()) {
      clearDraft();
      return;
    }
    persistDraft(latestSnapshot);
  };

  const dispatchKeepalive = () => {
    if (!options.saveOnPageHide || !latestSnapshot || keepaliveVersion === changeVersion) return false;
    keepaliveVersion = changeVersion;
    options.saveOnPageHide(clone(latestSnapshot), baselineSnapshot ? clone(baselineSnapshot) : null);
    return true;
  };

  const handlePageHide = () => {
    options.beforePageHideSave?.();
    persistCurrentDraft();
    if (saveStatus === 'unsaved') {
      if (latestSnapshot) {
        clearSaveTimer();
        if (options.saveOnPageHide) {
          dispatchKeepalive();
          return;
        }
      }
      void flush();
    }
  };

  const handleVisibilityChange = () => {
    if (document.visibilityState === 'hidden') {
      handlePageHide();
    } else if (saveStatus === 'unsaved') {
      void flush();
    }
  };

  // 网络恢复时续传已有草稿，不要求用户重新输入或手动保存。
  const handleOnline = () => {
    if (saveStatus === 'unsaved') void flush();
  };

  const start = () => {
    abandoned = false;
    if (typeof window === 'undefined') return;
    window.addEventListener('pagehide', handlePageHide);
    window.addEventListener('online', handleOnline);
    document.addEventListener('visibilitychange', handleVisibilityChange);
  };

  const dispose = ({ flush: flushPending = true } = {}) => {
    abandoned = !flushPending;
    clearSaveTimer();
    clearDraftPersistTimer();
    persistCurrentDraft();
    if (flushPending && saveStatus === 'unsaved') {
      if (options.saveOnPageHide) dispatchKeepalive();
      else void flush();
    }
    if (typeof window !== 'undefined') {
      window.removeEventListener('pagehide', handlePageHide);
      window.removeEventListener('online', handleOnline);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    }
  };

  return {
    start,
    dispose,
    hasUnsavedChanges,
    loadSnapshot,
    restoreDraft,
    markDirty,
    flush,
    clearDraft,
    getLatestSnapshot,
    getBaselineSnapshot
  };
};
