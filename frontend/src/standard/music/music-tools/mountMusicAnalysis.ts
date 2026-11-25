import { createApp, h, shallowRef } from 'vue'
import type { MusicToolInfo } from '@/api/musicTools'
import { contextMenuDirective } from '@/directives/contextMenu'
import MusicAnalysisWorkspace from './MusicAnalysisWorkspace.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

export function mountMusicAnalysis(host: HTMLElement, initialMode: 'separate' | 'humming' | 'multitrack',
  initial: { active: boolean; toolInfo: MusicToolInfo | null }) {
  const state = shallowRef(initial)
  const app = createApp({ render: () => h(MusicAnalysisWorkspace, { initialMode, ...state.value }) })
  app.directive('context-menu', contextMenuDirective)
  app.mount(host)
  return {
    update: (next: typeof initial) => { state.value = next },
    dispose: () => app.unmount(),
  }
}
