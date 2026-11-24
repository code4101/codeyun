import { defineStore } from 'pinia'

import {
  fetchAccessContext,
  fetchAccessContextRevision,
  type FeatureAccessContext,
  type FeatureAccessFlatItem,
} from '@/api/access'
import { useUserStore } from '@/store/userStore'

// A cached directory stays usable while a small revision request confirms it.
// Only one full-context request and one revision request can run per session.
const contextRequests = new WeakMap<object, { token: string | null; id: object; promise: Promise<FeatureAccessContext | null> }>()
const revisionRequests = new WeakMap<object, { token: string | null; promise: Promise<void> }>()
const verificationRequests = new WeakMap<object, { token: string | null; promise: Promise<void> }>()
const contextUpdates = new WeakMap<object, { token: string | null; stop: () => void }>()
const CONTEXT_CACHE_KEY = 'codeyun:feature-access-context:v3'
const LEGACY_CONTEXT_CACHE_KEY = 'codeyun:feature-access-context:v2'
const CONTEXT_CACHE_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000
const REVISION_CHECK_INTERVAL_MS = 5 * 60 * 1000
const VERIFICATION_RETRY_TIMEOUT_MS = 5_000

interface FeatureAccessContextCache {
  authKey: string
  savedAt: number
  context: FeatureAccessContext
}

interface FeatureAccessState {
  context: FeatureAccessContext | null
  contextToken: string | null | undefined
  revision: string | null
  loading: boolean
  refreshing: boolean
  checkingRevision: boolean
  verifying: boolean
  loaded: boolean
  verified: boolean
  error: string | null
  stale: boolean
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

function parseCachedContext(raw: string | null, authKey: string, enforceAge: boolean): FeatureAccessContext | null {
  if (!raw) return null
  try {
    const payload = JSON.parse(raw) as Partial<FeatureAccessContextCache>
    if (payload.authKey !== authKey || !payload.context || typeof payload.savedAt !== 'number') return null
    if (enforceAge && Date.now() - payload.savedAt > CONTEXT_CACHE_MAX_AGE_MS) return null
    return payload.context
  } catch {
    return null
  }
}

function readCachedContext(authKey: string): FeatureAccessContext | null {
  if (typeof window === 'undefined') return null
  try {
    const current = parseCachedContext(window.localStorage.getItem(CONTEXT_CACHE_KEY), authKey, true)
    if (current) return current
    // Migrate the previous short-lived cache once. Its token scope still prevents
    // one account from displaying another account's navigation.
    return parseCachedContext(window.localStorage.getItem(LEGACY_CONTEXT_CACHE_KEY), authKey, false)
  } catch {
    return null
  }
}

function writeCachedContext(authKey: string, context: FeatureAccessContext) {
  if (typeof window === 'undefined') return
  try {
    const payload: FeatureAccessContextCache = {
      authKey,
      savedAt: Date.now(),
      context,
    }
    window.localStorage.setItem(CONTEXT_CACHE_KEY, JSON.stringify(payload))
    window.localStorage.removeItem(LEGACY_CONTEXT_CACHE_KEY)
  } catch {
    // localStorage may be unavailable or full; network access remains authoritative.
  }
}

function clearCachedContext() {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(CONTEXT_CACHE_KEY)
    window.localStorage.removeItem(LEGACY_CONTEXT_CACHE_KEY)
  } catch { return }
}

function isUnauthorized(error: any) {
  const status = error?.response?.status
  return status === 401 || status === 403
}

function isRetryableVerificationError(error: unknown) {
  const failure = error as { code?: string; response?: { status?: number } } | null
  const status = failure?.response?.status
  if (status !== undefined) return status === 408 || (status >= 500 && status < 600)
  return ['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].some(code => code === failure?.code)
}

export const useFeatureAccessStore = defineStore('feature-access', {
  state: (): FeatureAccessState => ({
    context: null,
    contextToken: undefined,
    revision: null,
    loading: false,
    refreshing: false,
    checkingRevision: false,
    verifying: false,
    loaded: false,
    verified: false,
    error: null,
    stale: false,
  }),

  getters: {
    flatItems: (state): Record<string, FeatureAccessFlatItem> => state.context?.flat_items ?? {},
    isReady: (state) => state.loaded && !!state.context && state.contextToken === useUserStore().token,
    isVerified(): boolean { return this.isReady && this.verified },
    isVerificationPending: (state) => state.verifying || state.checkingRevision || state.loading,
    isAllowed: (state) => (key: string | null | undefined) => {
      if (!key || !state.context) return false
      const item = state.context.flat_items[key]
      return Boolean(item?.effective_value)
    },
    getItem: (state) => (key: string | null | undefined) => {
      if (!key) return null
      return state.context?.flat_items[key] ?? null
    },
  },

  actions: {
    applyContext(context: FeatureAccessContext, token: string | null, verified = true) {
      this.context = context
      this.contextToken = token
      this.revision = context.navigation_revision ?? null
      this.error = null
      this.loaded = true
      this.verified = verified
      this.stale = false
    },

    async loadContext(force = false, timeout?: number): Promise<FeatureAccessContext | null> {
      const userStore = useUserStore()
      const token = userStore.token
      const pending = contextRequests.get(this)
      if (pending?.token === token) return pending.promise
      if (this.isReady && !force) return this.context
      if (this.contextToken !== token) {
        this.context = null
        this.revision = null
        this.loaded = false
        this.verified = false
        this.error = null
        this.stale = false
      }

      const authKey = hashToken(token)
      if (!force && !this.context) {
        const cachedContext = readCachedContext(authKey)
        if (cachedContext) {
          this.applyContext(cachedContext, token, false)
          return cachedContext
        }
      }

      this.loading = true
      if (this.context) this.refreshing = true
      const requestId = {}
      const request: Promise<FeatureAccessContext | null> = (async () => {
        const nextContext = await fetchAccessContext(timeout)
        if (userStore.token !== token) return null
        if (contextRequests.get(this)?.id !== requestId) return nextContext
        if (token && !nextContext.subject.is_authenticated) {
          this.invalidateContext()
          this.error = '当前会话无法通过权限验证'
          return null
        }
        this.applyContext(nextContext, token)
        writeCachedContext(hashToken(userStore.token), nextContext)
        return nextContext
      })()
      contextRequests.set(this, { token, id: requestId, promise: request })

      try {
        return await request
      } catch (error: any) {
        if (contextRequests.get(this)?.promise === request && userStore.token === token) {
          if (isUnauthorized(error)) {
            this.invalidateContext()
          }
          if (this.isVerified) {
            // A usable snapshot should keep navigation available during a slow
            // public-network request. The next version or visibility check retries.
            this.stale = true
            this.error = null
          } else {
            this.error = error?.response?.data?.detail || error?.message || '加载功能权限失败'
          }
        }
        throw error
      } finally {
        if (contextRequests.get(this)?.promise === request) {
          contextRequests.delete(this)
          this.loading = false
          this.refreshing = false
        }
      }
    },

    async revalidateContext(contextTimeout?: number): Promise<void> {
      const userStore = useUserStore()
      const token = userStore.token
      if (!token || !this.isReady) return
      const pending = revisionRequests.get(this)
      if (pending?.token === token) return pending.promise

      this.checkingRevision = true
      let request!: Promise<void>
      request = (async () => {
        try {
          const remote = await fetchAccessContextRevision()
          if (userStore.token !== token || revisionRequests.get(this)?.promise !== request) return
          if (!this.revision || this.revision !== remote.revision || this.context?.subject.user_id !== remote.user_id) {
            this.verified = false
            await this.loadContext(true, contextTimeout)
            return
          }
          this.verified = true
          this.stale = false
          this.error = null
        } catch (error) {
          if (userStore.token === token && revisionRequests.get(this)?.promise === request) {
            if (isUnauthorized(error)) this.invalidateContext()
            this.stale = this.isVerified
            this.error = this.isVerified ? null : '暂时无法确认页面访问权限'
          }
          throw error
        } finally {
          if (revisionRequests.get(this)?.promise === request) {
            revisionRequests.delete(this)
            this.checkingRevision = false
          }
        }
      })()
      revisionRequests.set(this, { token, promise: request })
      return request
    },

    async refreshContext() {
      const context = await this.loadContext(true)
      this.stale = false
      return context
    },

    async ensureLoaded() {
      return this.loadContext(false)
    },

    async ensureVerified(): Promise<void> {
      const userStore = useUserStore()
      const token = userStore.token
      if (this.isVerified) return
      const pending = verificationRequests.get(this)
      if (pending?.token === token) return pending.promise

      const verify = async (timeout?: number) => {
        const context = await this.loadContext(false, timeout)
        if (!context || userStore.token !== token || this.isVerified) return
        if (token && context.navigation_revision) await this.revalidateContext(timeout)
        else await this.loadContext(true, timeout)
      }
      this.verifying = true
      const request = verify().catch(async (error: unknown) => {
        if (userStore.token !== token || this.isVerified || !isRetryableVerificationError(error)) throw error
        await verify(VERIFICATION_RETRY_TIMEOUT_MS)
      })
      verificationRequests.set(this, { token, promise: request })
      try {
        await request
      } finally {
        if (verificationRequests.get(this)?.promise === request) {
          verificationRequests.delete(this)
          this.verifying = false
        }
      }
    },

    invalidateContext() {
      clearCachedContext()
      contextRequests.delete(this)
      revisionRequests.delete(this)
      this.context = null
      this.revision = null
      this.loading = false
      this.refreshing = false
      this.checkingRevision = false
      this.loaded = false
      this.verified = false
    },

    startContextUpdates() {
      const userStore = useUserStore()
      const token = userStore.token
      contextUpdates.get(this)?.stop()
      if (!token || typeof window === 'undefined') return () => undefined
      let stopped = false
      let socket: WebSocket | null = null
      let reconnectTimer: number | undefined
      let reconnectDelay = 1000

      const check = () => {
        if (!stopped && userStore.token === token && document.visibilityState !== 'hidden') {
          void this.revalidateContext().catch(() => undefined)
        }
      }
      const scheduleReconnect = () => {
        if (stopped || userStore.token !== token) return
        window.clearTimeout(reconnectTimer)
        reconnectTimer = window.setTimeout(connect, reconnectDelay)
        reconnectDelay = Math.min(reconnectDelay * 2, 30_000)
      }
      const connect = () => {
        if (stopped || userStore.token !== token || typeof WebSocket === 'undefined') return
        if (!navigator.onLine) {
          scheduleReconnect()
          return
        }
        const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
        const nextSocket = new WebSocket(`${protocol}//${window.location.host}/api/access/context/events`, token)
        socket = nextSocket
        nextSocket.onopen = () => {
          reconnectDelay = 1000
        }
        nextSocket.onmessage = (event) => {
          try {
            const message = JSON.parse(String(event.data)) as { type?: string; revision?: string }
            if ((message.type === 'access-context-changed' || message.type === 'access-context-revision')
                && (!this.isVerified || message.revision !== this.revision)) check()
          } catch {
            // Ignore malformed event payloads; periodic revision checks still work.
          }
        }
        nextSocket.onerror = () => nextSocket.close()
        nextSocket.onclose = (event) => {
          if (socket !== nextSocket) return
          socket = null
          if (stopped || userStore.token !== token) return
          if (event.code === 4401 || event.code === 4403) {
            this.invalidateContext()
            this.error = '当前会话无法通过权限验证'
          } else scheduleReconnect()
        }
      }
      const resume = () => {
        reconnectDelay = 1000
        check()
        if (!socket || socket.readyState === WebSocket.CLOSED) {
          window.clearTimeout(reconnectTimer)
          connect()
        }
      }

      connect()
      const interval = window.setInterval(check, REVISION_CHECK_INTERVAL_MS)
      window.addEventListener('online', resume)
      document.addEventListener('visibilitychange', resume)
      const stop = () => {
        stopped = true
        window.clearTimeout(reconnectTimer)
        window.clearInterval(interval)
        window.removeEventListener('online', resume)
        document.removeEventListener('visibilitychange', resume)
        socket?.close()
        socket = null
      }
      contextUpdates.set(this, { token, stop })
      return stop
    },

    clearContext() {
      contextUpdates.get(this)?.stop()
      contextUpdates.delete(this)
      contextRequests.delete(this)
      revisionRequests.delete(this)
      this.contextToken = undefined
      this.context = null
      this.revision = null
      this.loaded = false
      this.verified = false
      this.loading = false
      this.refreshing = false
      this.error = null
      this.stale = false
      clearCachedContext()
    },
  },
})
