const endpoint = '/api/auth/me/navigation-preferences'
export const accountMenuPath = '/system/my-account'

interface PreferenceChange {
  key: string
  title: string
  hidden: boolean
}

interface PreferenceAccount {
  owner: number | undefined
  generation: number
  token: string | null
}

interface PreferenceSnapshot {
  hidden: Record<string, string>
  busy: boolean
  loaded: boolean
  error: string
}

const initialState: PreferenceSnapshot = { hidden: {}, busy: false, loaded: false, error: '' }

/** Personal menu visibility belongs to an account session and is applied after access decisions. */
export function createNavigationPreferences(fetchPreferences: typeof fetch = fetch) {
  let state: Readonly<PreferenceSnapshot> = initialState
  let account: PreferenceAccount | undefined
  let active: AbortController | undefined
  const listeners = new Set<() => void>()

  function update(changes: Partial<PreferenceSnapshot>) {
    state = { ...state, ...changes }
    for (const listener of listeners) listener()
  }

  async function request(change?: PreferenceChange) {
    const token = account?.token
    if (!token || account?.owner == null || active) return

    const current = new AbortController()
    active = current
    const timeout = setTimeout(() => current.abort(), 15_000)
    update({ busy: true, error: '' })

    try {
      // Use the captured token for the entire operation, including writes.
      const response = await fetchPreferences(endpoint, {
        method: change ? 'PATCH' : 'GET',
        headers: { Authorization: `Bearer ${token}`, ...(change ? { 'Content-Type': 'application/json' } : {}) },
        body: change ? JSON.stringify(change) : undefined,
        signal: current.signal,
      })
      if (!response.ok) throw new Error(String(response.status))
      const hidden = await response.json() as Record<string, string>
      if (active === current) update({ hidden, loaded: true })
    } catch {
      if (active === current) update({ error: change ? '菜单配置未保存，请重试。' : '菜单配置加载失败。' })
    } finally {
      clearTimeout(timeout)
      if (active === current) {
        active = undefined
        update({ busy: false })
      }
    }
  }

  function setAccount(next: PreferenceAccount) {
    const sameOwner = account?.owner === next.owner && account?.generation === next.generation
      && Boolean(account?.token) === Boolean(next.token)
    account = { ...next }
    if (sameOwner) return
    active?.abort()
    active = undefined
    update(initialState)
    void request()
  }

  return {
    setAccount,
    request,
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
  }
}

export type NavigationPreferences = ReturnType<typeof createNavigationPreferences>
