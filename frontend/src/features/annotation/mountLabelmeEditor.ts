import { ElLoading } from 'element-plus'
import { createApp, h, shallowRef } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { LabelmeEditorBinding, MountedLabelmeEditor } from './labelmeEditorContract'
import LabelmeWorkspace from './LabelmeWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountLabelmeEditor(host: HTMLElement, binding: LabelmeEditorBinding): MountedLabelmeEditor {
  const state = shallowRef(binding.state)
  const editor = shallowRef<{ confirmDiscardUnsavedChanges: (reason: string) => boolean } | null>(null)
  const app = createApp({ render: () => h(LabelmeWorkspace, { ref: editor, binding: { ...binding, state: state.value } }) })
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return {
    update: next => { state.value = next },
    confirmDiscard: reason => editor.value?.confirmDiscardUnsavedChanges(reason) ?? true,
    unmount: () => app.unmount(),
  }
}
