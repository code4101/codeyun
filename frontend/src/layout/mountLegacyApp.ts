import { createApp, h, type Ref } from 'vue'
import { createPinia } from 'pinia'
import type { Router } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import type { FeatureAccessSession } from '@/features/access/featureAccessSession'
import { featureAccessSessionKey } from '@/store/featureAccessStore'
import { accountSessionKey } from '@/store/userStore'
import LegacyRouteOutlet from './LegacyRouteOutlet.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

interface LegacyOutletOptions {
  router: Router
  account: AccountSession
  permissions: FeatureAccessSession
  target: Readonly<Ref<HTMLDivElement | null>>
  setPending: (pending: boolean) => void
}

/** Only legacy business views need a Vue app, router injection or Pinia. */
export function mountLegacyApp({ router, account, permissions, target, setPending }: LegacyOutletOptions) {
  const app = createApp({ render: () => h(LegacyRouteOutlet, { target: target.value, onFallback: setPending }) })
  app.provide(accountSessionKey, account)
  app.provide(featureAccessSessionKey, permissions)
  app.directive('context-menu', contextMenuDirective)
  app.use(createPinia())
  app.use(router)
  app.mount(document.createElement('div'))
}
