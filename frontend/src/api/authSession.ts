import api from '@/api'

interface SessionTokens {
  access_token: string
  refresh_token?: string | null
}

interface RegistrationValues {
  username: string
  password: string
  email?: string
  nickname?: string
  phone?: string
}

export const PANEL_LOGIN_PARAM = 'codeyunPanel'
export const PANEL_AUTH_MESSAGE = 'codeyun-panel-auth'

export async function requestLogin(username: string, password: string) {
  const { data } = await api.post<SessionTokens>('/auth/login/json', { username, password })
  if (typeof data?.access_token !== 'string' || !data.access_token) throw new Error('登录响应缺少访问令牌')
  return data
}

export async function requestRegistration(values: RegistrationValues) {
  await api.post('/auth/register', values)
}

export function persistSessionTokens(accessToken: string, refreshToken?: string | null) {
  localStorage.setItem('token', accessToken)
  if (refreshToken) localStorage.setItem('refresh_token', refreshToken)
  else localStorage.removeItem('refresh_token')
}

export function authFailureMessage(error: unknown, fallback: string) {
  const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' && detail ? detail : fallback
}
