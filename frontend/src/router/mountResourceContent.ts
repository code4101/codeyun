import { ElConfigProvider, ElLoading } from 'element-plus'
import { zhCn } from 'element-plus/es/locale/index'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, ref, type Component } from 'vue'
import { createMemoryHistory, createRouter, type RouteLocationRaw } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import { resetNoteTypePaletteState } from '@/features/notes/noteTypePaletteState'
import { accountSessionKey } from '@/store/userStore'
import { resourcePages } from './resourcePages'
import type { ReactRouteServices } from './reactRoute'
import '@/directives/contextMenu.css'
import 'dayjs/locale/zh-cn'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export async function mountResourceContent(View: Component, host: HTMLElement, services: ReactRouteServices, signal: AbortSignal) {
  const empty = { render: () => null }
  const router = createRouter({ history: createMemoryHistory(), routes: [
    ...resourcePages.map(page => ({ path: page.canonicalPath, name: page.routeName, component: empty,
      meta: { defaultUi: page.defaultUi, supportsContentOnly: page.supportsContentOnly } })),
    { path: '/login', name: 'Login', component: empty },
    { path: '/:pathMatch(.*)*', component: empty },
  ] })
  const replace = router.replace.bind(router)
  await replace(services.route.fullPath)
  signal.throwIfAborted()
  function forward(method: 'push' | 'replace', to: RouteLocationRaw) {
    if (!signal.aborted) {
      const target = router.resolve(to).fullPath
      if (method === 'replace' && services.navigation.replaceCurrent) {
        services.navigation.replaceCurrent(router.currentRoute.value.fullPath, target)
      } else services.navigation[method](target)
    }
    return Promise.resolve(undefined)
  }
  router.push = to => forward('push', to)
  router.replace = to => forward('replace', to)
  const content = ref<{ flush?: () => Promise<void> } | null>(null)
  const pinia = createPinia()
  const app = createApp({ render: () => h(ElConfigProvider, { locale: zhCn },
    { default: () => h(View, { ref: content, signal }) }) })
  app.use(router)
  app.use(pinia)
  app.provide(accountSessionKey, services.account)
  app.directive('loading', ElLoading.directive)
  app.directive('context-menu', contextMenuDirective)
  app.mount(host)
  let generation = services.account.getGeneration()
  const unsubscribe = services.account.subscribe(() => {
    const next = services.account.getGeneration()
    if (next !== generation) { generation = next; resetNoteTypePaletteState() }
  })
  return {
    locate(path: string) { if (!signal.aborted && path !== router.currentRoute.value.fullPath) void replace(path) },
    async flush() { await content.value?.flush?.() },
    dispose() { unsubscribe(); app.unmount(); disposePinia(pinia) },
  }
}
