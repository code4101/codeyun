import api from '@/api'
import { authFailureMessage, persistSessionTokens, requestLogin, requestRegistration } from '@/api/authSession'

export interface AccountUser {
  id: number
  username: string
  nickname: string
  avatar_url?: string | null
  password_needs_reset?: boolean | null
  phone?: string | null
  email?: string | null
  is_superuser: boolean
}

interface AccountSnapshot {
  token: string | null
  refreshToken: string | null
  user: AccountUser | null
  loading: boolean
  error: string | null
  profileFailed: boolean
}

const emptyAccount: AccountSnapshot = {
  token: null, refreshToken: null, user: null, loading: false, error: null, profileFailed: false,
}

function responseStatus(error: unknown) {
  return (error as { response?: { status?: number } } | null)?.response?.status
}

/** One account session per app. Renewing a token keeps the account generation. */
export function createAccountSession() {
  let state: Readonly<AccountSnapshot> = {
    ...emptyAccount,
    token: localStorage.getItem('token'),
    refreshToken: localStorage.getItem('refresh_token'),
  }
  let generation = 0
  let attempt: symbol | undefined
  let profileRequest: Promise<void> | undefined
  let refreshRequest: Promise<boolean> | undefined
  const listeners = new Set<() => void>()

  function update(changes: Partial<AccountSnapshot>) {
    state = { ...state, ...changes }
    for (const listener of listeners) listener()
  }

  function resetRequests() {
    generation += 1
    profileRequest = undefined
    refreshRequest = undefined
  }

  function updateAuthorization(token: string | null) {
    if (token) api.defaults.headers.common.Authorization = `Bearer ${token}`
    else delete api.defaults.headers.common.Authorization
  }

  function replaceAccount(token: string, refreshToken: string | null) {
    persistSessionTokens(token, refreshToken)
    resetRequests()
    updateAuthorization(token)
    update({ token, refreshToken, user: null, profileFailed: false, error: null, loading: attempt !== undefined })
  }

  function setTokens(token: string, refreshToken?: string | null) {
    attempt = undefined
    replaceAccount(token, refreshToken ?? null)
  }

  function logout() {
    attempt = undefined
    resetRequests()
    localStorage.removeItem('token')
    localStorage.removeItem('refresh_token')
    updateAuthorization(null)
    update(emptyAccount)
  }

  function fetchUserProfile(): Promise<void> {
    if (!state.token) return Promise.resolve()
    if (profileRequest) return profileRequest
    const current = generation
    updateAuthorization(state.token)
    const request = api.get<AccountUser>('/auth/me').then(({ data }) => {
      if (generation === current) update({ user: data, profileFailed: false })
    }).catch((error: unknown) => {
      if (generation !== current) return
      if (responseStatus(error) === 401) logout()
      else {
        update({ profileFailed: true })
        console.warn('Failed to fetch user profile (session kept):', error instanceof Error ? error.message : error)
      }
    }).finally(() => {
      if (profileRequest === request) profileRequest = undefined
    })
    profileRequest = request
    return request
  }

  function refreshAccessToken(): Promise<boolean> {
    if (!state.refreshToken) return Promise.resolve(false)
    if (refreshRequest) return refreshRequest
    const current = generation
    const request = api.post<{ access_token: string }>('/auth/refresh', { refresh_token: state.refreshToken })
      .then(({ data }) => {
        if (generation !== current || typeof data?.access_token !== 'string' || !data.access_token) return false
        persistSessionTokens(data.access_token, state.refreshToken)
        updateAuthorization(data.access_token)
        update({ token: data.access_token })
        return true
      }).catch((error: unknown) => {
        if (generation === current) {
          const status = responseStatus(error)
          if (status === 401 || status === 403) logout()
        }
        return false
      }).finally(() => {
        if (refreshRequest === request) refreshRequest = undefined
      })
    refreshRequest = request
    return request
  }

  async function authenticate(
    username: string, password: string, registration?: { email?: string; nickname?: string; phone?: string },
  ) {
    if (attempt) return false
    const current = Symbol()
    attempt = current
    update({ loading: true, error: null })
    let fallback = '注册失败'
    try {
      if (registration) await requestRegistration({ username, password, ...registration })
      if (attempt !== current) return false
      fallback = '登录失败'
      const tokens = await requestLogin(username, password)
      if (attempt !== current) return false
      replaceAccount(tokens.access_token, tokens.refresh_token ?? null)
      await fetchUserProfile()
      return attempt === current
    } catch (error) {
      if (attempt === current) update({ error: authFailureMessage(error, fallback) })
      return false
    } finally {
      if (attempt === current) {
        attempt = undefined
        update({ loading: false })
      }
    }
  }

  async function initialize() {
    if (!state.token) return
    const current = generation
    // Transient /auth/me failures keep the token and retry with bounded backoff.
    for (let i = 0; generation === current && !state.user && state.token; i += 1) {
      await fetchUserProfile()
      if (generation !== current || state.user || !state.token) return
      await new Promise(resolve => setTimeout(resolve, ([1, 2, 4, 8, 15][i] ?? 30) * 1000))
    }
  }

  function updateCurrentUser(user: AccountUser) {
    if (state.user?.id === user.id) update({ user })
  }

  async function updateMyAvatar(file: File | null) {
    const current = generation
    const form = new FormData()
    if (file) form.append('file', file)
    const { data } = file
      ? await api.post<AccountUser>('/auth/me/avatar', form)
      : await api.delete<AccountUser>('/auth/me/avatar')
    if (current === generation && state.user) update({ user: { ...state.user, avatar_url: data.avatar_url } })
  }

  async function updateMyProfile(profile: { username: string; nickname: string; phone: string; email: string }) {
    const current = generation
    const { data } = await api.patch<AccountUser>('/auth/me', profile)
    if (current === generation) update({ user: data })
  }

  async function changeMyPassword(newPassword: string, confirmPassword: string) {
    const current = generation
    await api.post('/auth/me/password', { new_password: newPassword, confirm_password: confirmPassword })
    if (current === generation && state.user) update({ user: { ...state.user, password_needs_reset: false } })
  }

  async function generateMyPassword() {
    const { data } = await api.post<{ password: string }>('/auth/me/password-generate')
    return data.password
  }

  async function assessMyPassword(password: string, signal?: AbortSignal) {
    const { data } = await api.post<{ score: number; label: string; accepted: boolean; reasons: string[] }>(
      '/auth/me/password-strength', { password }, { signal },
    )
    return data
  }

  return {
    getGeneration: () => generation,
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    setTokens, logout, fetchUserProfile, refreshAccessToken, initialize, updateCurrentUser,
    updateMyAvatar, updateMyProfile, changeMyPassword, generateMyPassword, assessMyPassword,
    login: (username: string, password: string) => authenticate(username, password),
    register: (username: string, password: string, email?: string, nickname?: string, phone?: string) =>
      authenticate(username, password, { email, nickname, phone }),
  }
}

export type AccountSession = ReturnType<typeof createAccountSession>
