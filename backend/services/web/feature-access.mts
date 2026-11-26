import type { IncomingMessage } from 'node:http'

type Decision = { allowed: true } | { allowed: false; status: 400 | 401 | 403; body: { detail: string }; challenge: string | null }

/** Ask the policy owner on the same host. Decisions are made per request. */
export function createFeatureAccessCheck(path: string, port: number, options?: { accept?: string; cookie?: boolean; denyBadRequest?: boolean }) {
  if (!Number.isInteger(port) || port < 1 || port > 65535 || !path.startsWith('/api/')) {
    throw new Error('Invalid local feature access check endpoint')
  }
  const endpoint = new URL(path, `http://127.0.0.1:${port}`)
  return async (request: IncomingMessage): Promise<Decision> => {
    const authorization = request.headers.authorization
    const headers: Record<string, string> = {}
    if (authorization) headers.Authorization = authorization
    if (options?.accept) headers.Accept = options.accept
    if (options?.cookie && request.headers.cookie) headers.Cookie = request.headers.cookie
    const response = await fetch(endpoint, {
      headers,
      redirect: 'error',
      signal: AbortSignal.timeout(2_000),
    })
    if (response.status === 204) return { allowed: true }
    const status = response.status
    if (status === 401 || status === 403 || (status === 400 && options?.denyBadRequest)) {
      const body: { detail?: unknown } = await response.json()
      if (typeof body.detail === 'string') {
        return { allowed: false, status, body: { detail: body.detail },
          challenge: response.headers.get('www-authenticate') }
      }
    }
    await response.body?.cancel().catch(() => {})
    throw new Error('Feature access decision unavailable')
  }
}
