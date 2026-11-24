import api from '@/api'
import { reactPage } from '@/router/reactPage'
import SoftwareDownloads, { type SoftwareDownloadsApi } from './SoftwareDownloads'
import type { SoftwareBundle } from './catalog'

const downloads: SoftwareDownloadsApi = {
  async fetchCatalog(signal) {
    const { data } = await api.get<{ items: SoftwareBundle[] }>('/admin-downloads/catalog', { signal })
    return data.items
  },
  async authorizeDownload(signal) {
    await api.post('/admin-downloads/session', undefined, { signal })
  },
}

export default reactPage(SoftwareDownloads, () => downloads)
