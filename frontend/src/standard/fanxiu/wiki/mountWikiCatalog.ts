import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef } from 'vue'
import { ElLoading } from 'element-plus'
import { contextMenuDirective } from '@/directives/contextMenu'
import { accountSessionKey } from '@/store/userStore'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import type { WikiCatalogActions, WikiCatalogSnapshot } from './wikiCatalogContract'
import WikiCatalog from './page.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountWikiCatalog(
  host: HTMLElement,
  account: ReactRouteServices['account'],
  navigation: ReactRouteServices['navigation'],
  initialRoute: ReactRouteServices['route'],
  signal: AbortSignal,
  publish: (snapshot: WikiCatalogSnapshot, actions: WikiCatalogActions) => void,
) {
  signal.throwIfAborted()
  const route = shallowRef(initialRoute)
  function replaceQuery(query: BrowserQuery) {
    if (signal.aborted) return
    const { fullPath, path, hash } = route.value
    navigation.replaceCurrent?.(fullPath, compatibilityHref({ path, hash, query }))
  }

  const pinia = createPinia()
  const app = createApp({ render: () => h(WikiCatalog, {
    signal, publish, route: route.value, replaceQuery, resolveHref: navigation.resolve,
  }) })
  app.use(pinia)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    setLocation: (location: ReactRouteServices['route']) => { if (!signal.aborted) route.value = location },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
