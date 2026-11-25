import client from '@/api'
import type { AccountSession } from '@/features/account/accountSession'
import { createApi, type FeedbackFilters, type HttpClient } from '@lingnet/api'

/** Both the React panels and the remaining Vue panels use the host's authentication and lifetime. */
export function createLingnetHostApi(account: AccountSession, signal: AbortSignal) {
  async function send<T>(request: () => Promise<{ data: T }>) {
    signal.throwIfAborted()
    const response = await request()
    signal.throwIfAborted()
    return response
  }
  const http: HttpClient = {
    get: <T>(path: string, config?: Parameters<HttpClient['get']>[1]) => send(() => client.get<T>(path, { ...config, signal })),
    post: <T>(path: string, data?: unknown, config?: Parameters<HttpClient['post']>[2]) => send(() => client.post<T>(path, data, { ...config, signal })),
    put: <T>(path: string, data?: unknown, config?: Parameters<HttpClient['put']>[2]) => send(() => client.put<T>(path, data, { ...config, signal })),
    delete: <T>(path: string, config?: Parameters<HttpClient['delete']>[1]) => send(() => client.delete<T>(path, { ...config, signal })),
  }
  const api = createApi({
    http, apiRoot: '/api',
    authHeaders: (): Record<string, string> => {
      signal.throwIfAborted()
      const token = account.getSnapshot().token
      return token ? { Authorization: `Bearer ${token}` } : {}
    },
  })
  return {
    ...api,
    async exportFeedback(filters: FeedbackFilters) {
      signal.throwIfAborted()
      const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
      const response = await client.get<Blob>('/lingnet/admin/feedback/export', { params, responseType: 'blob', signal })
      signal.throwIfAborted()
      const name = /filename="([^"]+)"/.exec(String(response.headers['content-disposition'] ?? ''))?.[1] || 'lingnet-feedback.jsonl'
      const url = URL.createObjectURL(response.data)
      Object.assign(document.createElement('a'), { href: url, download: name }).click()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    },
  }
}
