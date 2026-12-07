import {
  fetchAccessContext,
  fetchAccessContextRevision,
  type FeatureAccessContext,
} from '@/api/access'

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

export interface FeatureAccessState {
  context: FeatureAccessContext | null
  revision: string | null
  loading: boolean
  refreshing: boolean
  checkingRevision: boolean
  verifying: boolean
  verified: boolean
  error: string | null
  stale: boolean
}

export function readFeatureAccess(state: Readonly<FeatureAccessState>) {
  const context = state.context
  const flatItems = context?.flat_items ?? {}
  return {
    context,
    flatItems,
    isReady: Boolean(context),
    isVerified: state.verified,
    isVerificationPending: state.verifying || state.checkingRevision || state.loading,
    isAllowed: (key: string | null | undefined) => Boolean(key && flatItems[key]?.effective_value),
    loading: state.loading,
    error: state.error,
  }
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

function isUnauthorized(error: unknown) {
  const status = (error as { response?: { status?: number } } | null)?.response?.status
  return status === 401 || status === 403
}

function isRetryableVerificationError(error: unknown) {
  const failure = error as { code?: string; response?: { status?: number } } | null
  const status = failure?.response?.status
  if (status !== undefined) return status === 408 || (status >= 500 && status < 600)
  return ['ERR_NETWORK', 'ECONNABORTED', 'ETIMEDOUT'].some(code => code === failure?.code)
}

const emptyState: Readonly<FeatureAccessState> = {
  context: null,
  revision: null,
  loading: false,
  refreshing: false,
  checkingRevision: false,
  verifying: false,
  verified: false,
  error: null,
  stale: false,
}

/** Holds one account's permission snapshot and in-flight work for both UI runtimes. */
export function createFeatureAccessSession(initialToken: string | null) {
  let token = initialToken
  let state = emptyState
  let retryInitialContext = false
  let contextRequest: Promise<FeatureAccessContext | null> | undefined
  let revisionRequest: Promise<void> | undefined
  let verificationRequest: Promise<void> | undefined
  let stopUpdates: (() => void) | undefined
  const listeners = new Set<() => void>()

  function update(changes: Partial<FeatureAccessState>) {
    const keys = Object.keys(changes) as (keyof FeatureAccessState)[]
    if (keys.every(key => Object.is(state[key], changes[key]))) return
    state = { ...state, ...changes }
    for (const listener of listeners) listener()
  }

  function resetSession() {
    stopUpdates?.()
    retryInitialContext = false
    contextRequest = undefined
    revisionRequest = undefined
    verificationRequest = undefined
    update(emptyState)
  }

  function setToken(nextToken: string | null) {
    if (token === nextToken) return
    token = nextToken
    resetSession()
  }

  function applyContext(context: FeatureAccessContext, verified: boolean) {
    retryInitialContext = false
    update({ context, revision: context.navigation_revision ?? null, error: null, verified, stale: false })
  }

  function invalidateContext(error: string) {
    clearCachedContext()
    retryInitialContext = false
    contextRequest = undefined
    revisionRequest = undefined
    update({ ...emptyState, verifying: state.verifying, error })
  }

  async function loadContext(force = false, timeout?: number): Promise<FeatureAccessContext | null> {
    if (contextRequest) return contextRequest
    if (state.context && !force) return state.context
    const authKey = hashToken(token)
    if (!force) {
      const cached = readCachedContext(authKey)
      if (cached) {
        applyContext(cached, false)
        return cached
      }
    }

    const request = fetchAccessContext(timeout).then(context => {
      if (contextRequest !== request) return null
      if (token && !context.subject.is_authenticated) {
        invalidateContext('当前会话无法通过权限验证')
        return null
      }
      applyContext(context, true)
      if (contextRequest === request) writeCachedContext(authKey, context)
      return context
    }).catch((error: unknown) => {
      if (contextRequest === request) {
        retryInitialContext = !state.context && isRetryableVerificationError(error)
        const failure = error as { response?: { data?: { detail?: unknown } }; message?: string } | null
        const detail = failure?.response?.data?.detail
        const message = (typeof detail === 'string' && detail) || failure?.message || '加载功能权限失败'
        if (isUnauthorized(error)) invalidateContext(message)
        else if (state.verified) update({ stale: true, error: null })
        else update({ error: message })
      }
      throw error
    }).finally(() => {
      if (contextRequest === request) {
        contextRequest = undefined
        update({ loading: false, refreshing: false })
      }
    })
    contextRequest = request
    update({ loading: true, refreshing: Boolean(state.context) })
    return request
  }

  function revalidateContext(contextTimeout?: number): Promise<void> {
    if (!token) return Promise.resolve()
    // After a cold-start outage there is no revision to compare on reconnect.
    if (!state.context) return retryInitialContext ? ensureVerified() : Promise.resolve()
    if (revisionRequest) return revisionRequest

    const request = fetchAccessContextRevision().then(async remote => {
      if (revisionRequest !== request) return
      if (!state.revision || state.revision !== remote.revision || state.context?.subject.user_id !== remote.user_id) {
        update({ verified: false })
        if (revisionRequest === request) await loadContext(true, contextTimeout)
        return
      }
      update({ verified: true, stale: false, error: null })
    }).catch((error: unknown) => {
      if (revisionRequest === request) {
        if (isUnauthorized(error)) invalidateContext('暂时无法确认页面访问权限')
        else update({ stale: state.verified, error: state.verified ? null : '暂时无法确认页面访问权限' })
      }
      throw error
    }).finally(() => {
      if (revisionRequest === request) {
        revisionRequest = undefined
        update({ checkingRevision: false })
      }
    })
    revisionRequest = request
    update({ checkingRevision: true })
    return request
  }

  function ensureVerified(): Promise<void> {
    if (state.verified) return Promise.resolve()
    if (verificationRequest) return verificationRequest

    const verify = async (timeout?: number) => {
      if (verificationRequest !== request) return
      const context = await loadContext(false, timeout)
      if (!context || verificationRequest !== request || state.verified) return
      if (token && context.navigation_revision) await revalidateContext(timeout)
      else await loadContext(true, timeout)
    }
    const request = Promise.resolve().then(() => verify()).catch(async (error: unknown) => {
      if (verificationRequest !== request || state.verified || !isRetryableVerificationError(error)) throw error
      await verify(VERIFICATION_RETRY_TIMEOUT_MS)
    }).finally(() => {
      if (verificationRequest === request) {
        verificationRequest = undefined
        update({ verifying: false })
      }
    })
    verificationRequest = request
    update({ verifying: true })
    return request
  }

  function startContextUpdates() {
    stopUpdates?.()
    const sessionToken = token
    if (!sessionToken || typeof window === 'undefined') return () => undefined
    let stopped = false
    let socket: WebSocket | null = null
    let reconnectTimer: number | undefined
    let reconnectDelay = 1000

    const check = () => {
      if (!stopped && document.visibilityState !== 'hidden') {
        void revalidateContext().catch(() => undefined)
      }
    }
    const scheduleReconnect = () => {
      if (stopped) return
      window.clearTimeout(reconnectTimer)
      reconnectTimer = window.setTimeout(connect, reconnectDelay)
      reconnectDelay = Math.min(reconnectDelay * 2, 30_000)
    }
    const connect = () => {
      if (stopped || typeof WebSocket === 'undefined') return
      if (!navigator.onLine) {
        scheduleReconnect()
        return
      }
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const nextSocket = new WebSocket(`${protocol}//${window.location.host}/api/access/context/events`, sessionToken)
      socket = nextSocket
      nextSocket.onopen = () => { reconnectDelay = 1000 }
      nextSocket.onmessage = event => {
        try {
          const message = JSON.parse(String(event.data)) as { type?: string; revision?: string }
          if ((message.type === 'access-context-changed' || message.type === 'access-context-revision')
              && (!state.verified || message.revision !== state.revision)) check()
        } catch {
          // A malformed payload leaves the next periodic revision check in place.
        }
      }
      nextSocket.onerror = () => nextSocket.close()
      nextSocket.onclose = event => {
        if (stopped || socket !== nextSocket) return
        socket = null
        if (event.code === 4401 || event.code === 4403) invalidateContext('当前会话无法通过权限验证')
        else scheduleReconnect()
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
    const stop = () => {
      if (stopped) return
      stopped = true
      if (stopUpdates === stop) stopUpdates = undefined
      window.clearTimeout(reconnectTimer)
      window.clearInterval(interval)
      window.removeEventListener('online', resume)
      document.removeEventListener('visibilitychange', resume)
      socket?.close()
      socket = null
    }

    connect()
    const interval = window.setInterval(check, REVISION_CHECK_INTERVAL_MS)
    window.addEventListener('online', resume)
    document.addEventListener('visibilitychange', resume)
    stopUpdates = stop
    return stop
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    setToken,
    loadContext,
    revalidateContext,
    ensureVerified,
    startContextUpdates,
    dispose: resetSession,
  }
}

export type FeatureAccessSession = ReturnType<typeof createFeatureAccessSession>
