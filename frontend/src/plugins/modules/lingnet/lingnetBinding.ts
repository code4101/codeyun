import client from '@/api'
import type { AccountSession } from '@/features/account/accountSession'
import type { HttpClient, LingnetHostBinding } from '@lingnet/workspaceApi'

export function createLingnetBinding(account: AccountSession, signal: AbortSignal): LingnetHostBinding {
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
  return {
    http, apiRoot: '/api',
    outboxOwner: () => {
      const user = account.getSnapshot().user
      return user ? String(user.id) : undefined
    },
    authHeaders: (): Record<string, string> => {
      signal.throwIfAborted()
      const token = account.getSnapshot().token
      return token ? { Authorization: `Bearer ${token}` } : {}
    },
  }
}
