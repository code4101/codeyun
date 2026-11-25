import { createPinia, disposePinia } from 'pinia'
import { createApp, defineComponent, h, onBeforeUnmount, ref, watchEffect, type PropType } from 'vue'
import { createMemoryHistory, createRouter, type RouteLocationRaw } from 'vue-router'
import { ElLoading } from 'element-plus'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import ClusterFileBrowser from '../files/page.vue'
import type { CourseFileBrowser, CourseToolbarScope, CourseToolbarTarget } from './browserContract'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

/** Vue owns the directory and player until the shared file browser migrates.
 * React owns the toolbar mounted in the existing browser's slot. */
export async function mountChanFileBrowser(
  host: HTMLElement,
  { account, route, navigation }: ReactRouteServices,
  signal: AbortSignal,
  publish: (target: CourseToolbarTarget | null) => void,
) {
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  const replace = router.replace.bind(router)
  const push = router.push.bind(router)
  await replace(route.fullPath)
  signal.throwIfAborted()

  async function forward(method: 'push' | 'replace', target: RouteLocationRaw) {
    if (signal.aborted) return
    const resolved = router.resolve(target)
    if (resolved.path !== route.path) {
      navigation[method](resolved.fullPath)
      return
    }
    const result = await (method === 'push' ? push : replace)(target)
    if (!result && !signal.aborted) navigation[method](resolved.fullPath)
    return result
  }
  router.push = target => forward('push', target)
  router.replace = target => forward('replace', target)

  const SlotHost = defineComponent({
    props: { scope: { type: Object as PropType<CourseToolbarScope>, required: true } },
    setup(props) {
      const node = ref<HTMLDivElement | null>(null)
      watchEffect(() => {
        if (node.value) publish({ host: node.value, scope: props.scope })
      }, { flush: 'post' })
      onBeforeUnmount(() => publish(null))
      return () => h('div', { ref: node, class: 'course-toolbar-host' })
    },
  })
  const browser = ref<CourseFileBrowser | null>(null)
  const pinia = createPinia()
  const app = createApp({
    render: () => h(ClusterFileBrowser, {
      ref: browser,
      fixedDeviceId: 'codepc_mf',
      fixedRootPath: String.raw`D:\data\m2311禅课合辑`,
    }, {
      'toolbar-after': (scope: CourseToolbarScope) => h(SlotHost, { scope }),
    }),
  })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return {
    browser,
    sync: (fullPath: string) => {
      if (!signal.aborted && router.currentRoute.value.fullPath !== fullPath) void replace(fullPath)
    },
    unmount: () => {
      app.unmount()
      disposePinia(pinia)
    },
  }
}
