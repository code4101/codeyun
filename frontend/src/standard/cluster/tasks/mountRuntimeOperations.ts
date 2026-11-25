import { createApp, h, shallowRef } from 'vue'
import { ElLoading } from 'element-plus'
import { contextMenuDirective } from '@/directives/contextMenu'
import RuntimeOperations from './RuntimeOperations.vue'
import type { MountedRuntimeOperations, RuntimeOperationsBinding } from './runtimeOperationsContract'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountRuntimeOperations(host: HTMLElement, binding: RuntimeOperationsBinding): MountedRuntimeOperations {
  const state = shallowRef(binding.state)
  const app = createApp({ render: () => h(RuntimeOperations, { external: { ...binding, state: state.value } }) })
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return { update: next => { state.value = next }, unmount: () => app.unmount() }
}
