import { ElLoading } from 'element-plus'
import { createPinia, disposePinia } from 'pinia'
import { createApp, h, ref, shallowRef } from 'vue'
import type { Device } from '@/api/deviceEntries'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import type { BrowserQuery } from '@/router/resolveCompatibility'
import type { AnnotationControls, AnnotationMode, AnnotationWorkspaceHandle } from './annotationControls'
import AnnotationWorkspace from './AnnotationWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountAnnotationWorkspace(host: HTMLElement, account: AccountSession, entryId: string,
  devices: Device[], mode: AnnotationMode, initialQuery: BrowserQuery, signal: AbortSignal,
  report: (controls: AnnotationControls) => void,
): AnnotationWorkspaceHandle {
  signal.throwIfAborted()
  const query = shallowRef(initialQuery)
  const workspace = ref<{ flush: () => Promise<boolean> } | null>(null)
  const pinia = createPinia()
  const app = createApp({ render: () => h(AnnotationWorkspace, {
    ref: workspace, entryId, devices, mode, query: query.value, signal, report,
  }) })
  app.use(pinia)
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    flush: async () => await workspace.value?.flush() ?? true,
    setQuery: value => { if (!signal.aborted) query.value = value },
    unmount: () => { app.unmount(); disposePinia(pinia) },
  }
}
