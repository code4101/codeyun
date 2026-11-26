import { ElLoading } from 'element-plus'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { ReactRouteServices } from '@/router/reactRoute'
import { accountSessionKey } from '@/store/userStore'
import type { FileMediaBinding, MountedFileMedia } from './fileMediaContract'
import ClusterFileMedia from './page.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountFileMedia(host: HTMLElement, account: ReactRouteServices['account'], binding: FileMediaBinding): MountedFileMedia {
  const state = shallowRef(binding.state)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  const pinia = createPinia()
  const app = createApp({ render: () => h(ClusterFileMedia, { external: { ...binding, state: state.value } }) })
  app.use(pinia)
  app.use(router)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    update: next => { state.value = next },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
