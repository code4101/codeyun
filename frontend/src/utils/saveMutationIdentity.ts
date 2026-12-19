import { createUuid } from './randomId'

let pageClientInstanceId = ''
const PAGE_CLIENT_INSTANCE_STORAGE_KEY = 'codeyun.save-client-instance.v1'

export const getSaveClientInstanceId = () => {
  if (pageClientInstanceId) return pageClientInstanceId

  if (typeof window !== 'undefined') {
    try {
      const storage = window.sessionStorage
      const storedId = storage.getItem(PAGE_CLIENT_INSTANCE_STORAGE_KEY)
      if (storedId) {
        pageClientInstanceId = storedId
        return pageClientInstanceId
      }
      pageClientInstanceId = `page-${createUuid()}`
      storage.setItem(PAGE_CLIENT_INSTANCE_STORAGE_KEY, pageClientInstanceId)
      return pageClientInstanceId
    } catch {
      // Storage may be disabled; the in-memory identity still isolates this page lifecycle.
    }
  }

  pageClientInstanceId = `page-${createUuid()}`
  return pageClientInstanceId
}

export const createSaveMutationId = () => `mutation-${createUuid()}`
