import { ElLoading } from 'element-plus'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { DeviceDirectoryItem } from '@/api/deviceFiles'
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
  const browser = shallowRef<{ openFallbackFilePreview: (item: DeviceDirectoryItem) => Promise<void> } | null>(null)
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }],
  })
  const pinia = createPinia()
  const app = createApp({ render: () => h(ClusterFileMedia, { ref: browser, external: { ...binding, state: state.value } }) })
  app.use(pinia)
  app.use(router)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    update: next => { state.value = next },
    preview: item => { void browser.value?.openFallbackFilePreview(item) },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
