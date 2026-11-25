import { ElLoading } from 'element-plus'
import { createApp, defineAsyncComponent, h, shallowRef } from 'vue'
import { contextMenuDirective } from '@/directives/contextMenu'
import { API_KEY, type LingnetApi } from '@lingnet/api'
import { MARKDOWN_EDITOR } from '@lingnet/markdownEditing'
import type { LingnetTab } from './lingnetNavigation'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const panels = {
  sessions: defineAsyncComponent(() => import('@lingnet/SessionsPanel.vue')),
  skills: defineAsyncComponent(() => import('@lingnet/SkillsPanel.vue')),
  memory: defineAsyncComponent(() => import('@lingnet/MemoryPanel.vue')),
  combos: defineAsyncComponent(() => import('@lingnet/CombosPanel.vue')),
  node: defineAsyncComponent(() => import('@lingnet/NodePanel.vue')),
}
const editor = defineAsyncComponent(() => import('@/components/VuePlateEditorHost'))

export interface LingnetPanelsState {
  active: LingnetTab
  visited: readonly Exclude<LingnetTab, 'collection'>[]
  hash: string
}

export function mountLingnetPanels(
  host: HTMLElement,
  api: LingnetApi,
  signal: AbortSignal,
  initial: LingnetPanelsState,
  navigateHash: (hash: string, replace: boolean) => void,
) {
  const state = shallowRef(initial)
  const app = createApp({ render() {
    const { active, visited, hash } = state.value
    return visited.map(tab => h('section', {
        key: tab,
        class: ['lingnet-panel', { 'lingnet-panel-scroll': tab === 'node' }],
        hidden: tab !== active,
      }, [tab === 'sessions' ? h(panels.sessions, { active: active === tab, routeHash: hash, onNavigate: navigateHash })
        : h(panels[tab])]))
  } })
  app.provide(API_KEY, api)
  app.provide(MARKDOWN_EDITOR, editor)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return { update: (next: LingnetPanelsState) => { if (!signal.aborted) state.value = next }, unmount: () => app.unmount() }
}
