import { createApp, h } from 'vue'
import { createPinia, disposePinia } from 'pinia'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import ConfigSettings from './ConfigSettings.vue'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountConfigSettings(
  host: HTMLElement,
  account: AccountSession,
  mode: 'providers' | 'apps',
  provider: string,
  isCurrent: () => boolean,
  overview: () => void,
) {
  const pinia = createPinia()
  const app = createApp({
    render: () => h(ConfigSettings, { mode, initialProviderId: provider, isCurrent, onOverview: overview }),
  })
  app.use(pinia)
  app.provide(accountSessionKey, account)
  app.mount(host)
  return () => {
    app.unmount()
    disposePinia(pinia)
  }
}
