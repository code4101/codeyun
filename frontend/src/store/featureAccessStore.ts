import { defineStore } from 'pinia'

import { fetchAccessContext, type FeatureAccessContext, type FeatureAccessFlatItem } from '@/api/access'
import { useUserStore } from '@/store/userStore'

// Keep concurrent requests scoped to their store and session.
const contextRequests = new WeakMap<object, { token: string | null; id: object; promise: Promise<FeatureAccessContext | null> }>()
const CONTEXT_CACHE_KEY = 'codeyun:feature-access-context:v2'
const CONTEXT_CACHE_TTL_MS = 60 * 1000

interface FeatureAccessContextCache {
  authKey: string
  savedAt: number
  context: FeatureAccessContext
}

interface FeatureAccessState {
  context: FeatureAccessContext | null
  contextToken: string | null | undefined
  loading: boolean
  loaded: boolean
  error: string | null
}

function hashToken(value: string | null): string {
  if (!value) {
    return 'anonymous'
  }
  let hash = 2166136261
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index)
    hash = Math.imul(hash, 16777619)
  }
  return `token:${(hash >>> 0).toString(36)}:${value.length}`
}

function readCachedContext(authKey: string): FeatureAccessContext | null {
  if (typeof window === 'undefined') {
    return null
  }
  try {
    const raw = window.localStorage.getItem(CONTEXT_CACHE_KEY)
    if (!raw) {
      return null
    }
    const payload = JSON.parse(raw) as Partial<FeatureAccessContextCache>
    if (
      payload.authKey !== authKey
      || !payload.context
      || typeof payload.savedAt !== 'number'
      || Date.now() - payload.savedAt > CONTEXT_CACHE_TTL_MS
    ) {
      return null
    }
    return payload.context
  } catch {
    return null
  }
}

function writeCachedContext(authKey: string, context: FeatureAccessContext) {
  if (typeof window === 'undefined') {
    return
  }
  try {
    const payload: FeatureAccessContextCache = {
      authKey,
      savedAt: Date.now(),
      context,
    }
    window.localStorage.setItem(CONTEXT_CACHE_KEY, JSON.stringify(payload))
  } catch {
    // localStorage may be unavailable or full; the network path remains the source of truth.
  }
}

function clearCachedContext() {
  if (typeof window === 'undefined') {
    return
  }
  window.localStorage.removeItem(CONTEXT_CACHE_KEY)
}

export const useFeatureAccessStore = defineStore('feature-access', {
  state: (): FeatureAccessState => ({
    context: null,
    contextToken: undefined,
    loading: false,
    loaded: false,
    error: null,
  }),

  getters: {
    flatItems: (state): Record<string, FeatureAccessFlatItem> => state.context?.flat_items ?? {},
    isReady: (state) => state.loaded && !!state.context && state.contextToken === useUserStore().token,
    isAllowed: (state) => (key: string | null | undefined) => {
      if (!key || !state.context) {
        return false
      }
      const item = state.context.flat_items[key]
      return Boolean(item?.effective_value)
    },
    getItem: (state) => (key: string | null | undefined) => {
      if (!key) {
        return null
      }
      return state.context?.flat_items[key] ?? null
    },
  },

  actions: {
    async loadContext(force = false): Promise<FeatureAccessContext | null> {
      const userStore = useUserStore()
      const token = userStore.token
      const pending = contextRequests.get(this)
      if (pending?.token === token) return pending.promise
      if (this.isReady && !force) return this.context
      if (this.contextToken !== token) {
        this.context = null
        this.loaded = false
        this.error = null
      }

      const authKey = hashToken(userStore.token)
      if (!force) {
        const cachedContext = readCachedContext(authKey)
        if (cachedContext) {
          this.context = cachedContext
          this.contextToken = token
          this.loaded = true
          this.error = null
          return cachedContext
        }
      }

      this.loading = true
      const requestId = {}
      const request: Promise<FeatureAccessContext | null> = (async () => {
        // Invalid credentials return 401 and are repaired by the shared API client.
        const nextContext = await fetchAccessContext()

        // A refresh or account switch can happen while the request is in flight.
        // Rejoin the current session's request instead of publishing the old response.
        if (userStore.token !== token) return this.loadContext()
        if (contextRequests.get(this)?.id !== requestId) return nextContext
        this.context = nextContext
        this.contextToken = token
        this.error = null
        this.loaded = true
        writeCachedContext(hashToken(userStore.token), nextContext)
        return nextContext
      })()
      contextRequests.set(this, { token, id: requestId, promise: request })

      try {
        return await request
      } catch (error: any) {
        if (contextRequests.get(this)?.promise === request && userStore.token === token) {
          this.error = error?.response?.data?.detail || error?.message || '加载功能权限失败'
          if (!this.context) this.loaded = false
        }
        throw error
      } finally {
        if (contextRequests.get(this)?.promise === request) {
          contextRequests.delete(this)
          this.loading = false
        }
      }
    },

    async refreshContext() {
      return this.loadContext(true)
    },

    async ensureLoaded() {
      return this.loadContext(false)
    },

    clearContext() {
      contextRequests.delete(this)
      this.contextToken = undefined
      this.context = null
      this.loaded = false
      this.loading = false
      this.error = null
      clearCachedContext()
    },
  },
})
