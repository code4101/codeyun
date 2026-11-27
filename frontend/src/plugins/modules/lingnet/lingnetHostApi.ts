import client from '@/api'
import type { AccountSession } from '@/features/account/accountSession'
import { createWorkspaceApi, FEEDBACK_EXPORT, type FeedbackFilters, type HttpClient, type LingnetHostBinding } from '@lingnet/workspaceApi'
import { createMemoryApi } from '@lingnet/memoryApi'
import { createSkillApi } from '@lingnet/skillApi'
import { createDeviceApi } from '@lingnet/deviceApi'
import { createSessionNotesApi } from '@lingnet/sessionNotesApi'
import { createSideQuestionsApi } from '@lingnet/sideQuestionsApi'
import { createDeviceMessagesApi } from '@lingnet/deviceMessagesApi'
import { createCombosApi } from '@lingnet/combosApi'
import { createFolderDirectoryApi } from '@lingnet/folderDirectoryApi'
import { createSessionDocumentsApi } from '@lingnet/sessionDocumentsApi'
import { createChatAttachmentsApi } from '@lingnet/chatAttachmentsApi'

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
    authHeaders: (): Record<string, string> => {
      signal.throwIfAborted()
      const token = account.getSnapshot().token
      return token ? { Authorization: `Bearer ${token}` } : {}
    },
  }
}

/** Both the React panels and the remaining Vue panels use the host's authentication and lifetime. */
export function createLingnetHostApi(account: AccountSession, signal: AbortSignal) {
  const binding = createLingnetBinding(account, signal)
  const { http } = binding
  const api = createWorkspaceApi(binding)
  const categoryListeners = new Set<() => void>()
  function categoriesChanged() {
    if (!signal.aborted) categoryListeners.forEach(listener => listener())
  }
  return {
    ...api,
    ...createMemoryApi(http),
    ...createSkillApi(http),
    ...createDeviceApi(http),
    ...createDeviceMessagesApi(binding, signal),
    ...createCombosApi(http),
    ...createFolderDirectoryApi(http),
    ...createSessionNotesApi(http),
    ...createSessionDocumentsApi(binding, signal),
    ...createChatAttachmentsApi(binding, signal),
    ...createSideQuestionsApi(http),
    binding,
    subscribeFeedbackCategories(listener: () => void) {
      categoryListeners.add(listener)
      return () => { categoryListeners.delete(listener) }
    },
    async addFeedbackCategory(...args: Parameters<typeof api.addFeedbackCategory>) {
      const category = await api.addFeedbackCategory(...args)
      categoriesChanged()
      return category
    },
    async updateFeedbackCategory(...args: Parameters<typeof api.updateFeedbackCategory>) {
      const category = await api.updateFeedbackCategory(...args)
      categoriesChanged()
      return category
    },
    async exportFeedback(filters: FeedbackFilters = {}) {
      signal.throwIfAborted()
      const params = Object.fromEntries(Object.entries(filters).filter(([, value]) => value))
      const response = await client.get<Blob>(FEEDBACK_EXPORT, { params, responseType: 'blob', signal })
      signal.throwIfAborted()
      const name = /filename="([^"]+)"/.exec(String(response.headers['content-disposition'] ?? ''))?.[1] || 'lingnet-feedback.jsonl'
      const url = URL.createObjectURL(response.data)
      Object.assign(document.createElement('a'), { href: url, download: name }).click()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    },
  }
}

export type LingnetHostApi = ReturnType<typeof createLingnetHostApi>
