import { ElLoading } from 'element-plus'
import { createApp, h, shallowRef } from 'vue'
import type { HistoryPanelState, HistoryPanelTargets, MountedHistoryPanels, ThreadSurfaces } from './historyPanels'
import HistoryPanels from './HistoryPanels.vue'
import 'element-plus/es/components/loading/style/css'

export function mountHistoryPanels(
  targets: HistoryPanelTargets,
  initial: HistoryPanelState,
  signal: AbortSignal,
  onSurfaces: (surfaces: ThreadSurfaces) => void,
): MountedHistoryPanels {
  const state = shallowRef(initial)
  const mount = document.createElement('div')
  const app = createApp({
    setup: () => () => h(HistoryPanels, { targets, state: state.value, signal, onSurfaces }),
  })
  app.directive('loading', ElLoading.directive)
  app.mount(mount)
  return { update: value => { state.value = value }, unmount: () => app.unmount() }
}
