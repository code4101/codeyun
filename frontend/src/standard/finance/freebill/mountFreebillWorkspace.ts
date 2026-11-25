import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef, watch } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { FreebillDataset } from '@/api/freebill'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import FreebillWorkspace from './FreebillWorkspace.vue'
import type { FreebillTrendActions } from './FreebillTrendPanel'
import type { FreebillTrendView } from './trendPresentation'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export interface FreebillTrendSurface {
  view: FreebillTrendView
  actions: FreebillTrendActions
}

export async function mountFreebillWorkspace(
  host: HTMLElement,
  dataset: FreebillDataset,
  { account, route, navigation }: ReactRouteServices,
  signal: AbortSignal,
  onTrend: (trend: FreebillTrendSurface | null) => void,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  await router.replace(route.fullPath)
  signal.throwIfAborted()
  // Embedded sheets can request login and return through the main site navigation.
  router.beforeEach(to => {
    navigation.push(to.fullPath)
    return false
  })

  const workspace = shallowRef<InstanceType<typeof FreebillWorkspace> | null>(null)
  const actions: FreebillTrendActions = {
    changeGranularity: value => { void workspace.value?.changeTrendGranularity(value) },
    changeNature: value => { void workspace.value?.changeTrendStandardNature(value) },
    zoom: event => workspace.value?.handleTrendWheel(event),
    showRecords: (period, direction) => { void workspace.value?.showTrendPeriodRecords(period, direction) },
  }
  const pinia = createPinia()
  const app = createApp({ render: () => h(FreebillWorkspace, { dataset, ref: workspace }) })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.use(pinia)
  app.use(router)

  app.mount(host)
  const stopWatching = watch(() => workspace.value?.trend, view => {
    onTrend(view ? { view, actions } : null)
  }, { flush: 'post', immediate: true })

  return () => {
    stopWatching()
    app.unmount()
    disposePinia(pinia)
  }
}
