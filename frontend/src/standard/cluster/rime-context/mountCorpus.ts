import { createApp, h, ref } from 'vue'
import { ElButton, ElCheckbox, ElDialog, ElIcon, ElInput, ElInputNumber, ElLoading, ElOption, ElSelect, ElSwitch, ElTag, ElTooltip } from 'element-plus'
import RimeCorpus from './CorpusViews.vue'
import type { CorpusView } from './rimeView'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountCorpus(target: HTMLElement, entryId: string, initial: CorpusView, canSave: () => boolean) {
  const view = ref(initial)
  const component = ref<{ flushDraft(): Promise<boolean> } | null>(null)
  const app = createApp({ setup: () => () => h(RimeCorpus, { ref: component, entryId, view: view.value, canSave }) })
  for (const component of [ElButton, ElCheckbox, ElDialog, ElIcon, ElInput, ElInputNumber, ElOption, ElSelect, ElSwitch, ElTag, ElTooltip]) {
    app.component(component.name!, component)
  }
  app.directive('loading', ElLoading.directive)
  app.mount(target)
  return { update: (next: CorpusView) => { view.value = next }, flush: () => component.value?.flushDraft(), unmount: () => app.unmount() }
}
