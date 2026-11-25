import { ElLoading } from 'element-plus'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, ref } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import type { Device } from '@/api/deviceEntries'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import type { AnnotationControls, AnnotationMode, AnnotationWorkspaceHandle } from './annotationControls'
import AnnotationWorkspace from './AnnotationWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export async function mountAnnotationWorkspace(host: HTMLElement, account: AccountSession, entryId: string,
  devices: Device[], mode: AnnotationMode, path: string, signal: AbortSignal,
  report: (controls: AnnotationControls) => void,
): Promise<AnnotationWorkspaceHandle> {
  const router = createRouter({ history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }] })
  await router.replace(path)
  signal.throwIfAborted()
  const workspace = ref<{ flush: () => Promise<boolean> } | null>(null)
  const pinia = createPinia()
  const app = createApp({ render: () => h(AnnotationWorkspace, { ref: workspace, entryId, devices, mode, signal, report }) })
  app.use(pinia)
  app.use(router)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    flush: async () => await workspace.value?.flush() ?? true,
    setLocation: path => { if (!signal.aborted && path !== router.currentRoute.value.fullPath) void router.replace(path) },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
