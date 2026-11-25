import { createApp, h, type Component } from 'vue'
import { createPinia, disposePinia } from 'pinia'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountRankingActivity(host: HTMLElement, account: ReactRouteServices['account'], page: Component,
  props: Record<string, unknown>) {
  const pinia = createPinia()
  const app = createApp({
    render: () => h(page, { ...props, embedded: true }, {
      'activity-type-control': () => h('span', { hidden: true }),
    }),
  })
  app.provide(accountSessionKey, account)
  app.use(pinia)
  app.mount(host)
  return () => {
    app.unmount()
    disposePinia(pinia)
  }
}
