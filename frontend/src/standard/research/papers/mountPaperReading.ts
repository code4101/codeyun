import { createPinia, disposePinia } from 'pinia'
import { createApp, h } from 'vue'
import { createMemoryHistory, createRouter, RouterLink } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import { papersPath } from './paperDiscoveryData'
import type { PaperDetail } from './route'
import '@/directives/contextMenu.css'

export async function mountPaperReading(
  host: HTMLElement,
  paper: PaperDetail,
  reference: number | null,
  { account, route, navigation }: ReactRouteServices,
  signal: AbortSignal,
) {
  const paperPath = `${papersPath}/${encodeURIComponent(paper.id)}`
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  await router.replace(route.fullPath)
  router.beforeEach(to => {
    navigation.push(to.fullPath)
    return false
  })

  const render = reference === null
    ? await import('@/features/research/paper/PaperWorkbench.vue').then(({ default: Workbench }) =>
      () => h(Workbench, {
        paper: paper.id, meta: paper.meta, hasHtml: paper.has_html,
        title: paper.meta?.title || paper.id, refBase: paperPath,
      }, {
        navigation: () => h(RouterLink, { to: { path: papersPath, query: { c: paper.collection.id } } },
          () => `← 论文库 · ${paper.collection.name}`),
      }))
    : await import('@/features/research/paper/RefPaper.vue').then(({ default: RefPaper }) =>
      () => h(RefPaper, { paper: paper.id, n: reference }))
  signal.throwIfAborted()
  const pinia = createPinia()
  const app = createApp({ render })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return () => {
    app.unmount()
    disposePinia(pinia)
  }
}
