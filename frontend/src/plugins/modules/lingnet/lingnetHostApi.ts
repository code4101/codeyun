import client from '@/api'
import type { AccountSession } from '@/features/account/accountSession'
import { createWorkspaceApi, FEEDBACK_EXPORT, type FeedbackFilters } from '@lingnet/workspaceApi'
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
import { createLingnetBinding } from './lingnetBinding'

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
    getUserId: () => account.getSnapshot().user?.id,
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
