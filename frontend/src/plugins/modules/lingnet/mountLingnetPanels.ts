import { ElLoading } from 'element-plus'
import { createApp, defineAsyncComponent, h, shallowRef, Teleport } from 'vue'
import client from '@/api'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { AccountSession } from '@/features/account/accountSession'
import { API_KEY, createApi, type HttpClient } from '@lingnet/api'
import { MARKDOWN_EDITOR } from '@lingnet/markdownEditing'
import type { LingnetTab } from './lingnetNavigation'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/loading/style/css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'

const panels = {
  sessions: defineAsyncComponent(() => import('@lingnet/SessionsPanel.vue')),
  collection: defineAsyncComponent(() => import('@lingnet/CollectionPanel.vue')),
  skills: defineAsyncComponent(() => import('@lingnet/SkillsPanel.vue')),
  memory: defineAsyncComponent(() => import('@lingnet/MemoryPanel.vue')),
  combos: defineAsyncComponent(() => import('@lingnet/CombosPanel.vue')),
  node: defineAsyncComponent(() => import('@lingnet/NodePanel.vue')),
}
const codeSync = defineAsyncComponent(() => import('@lingnet/CodeSyncButton.vue'))
const document = defineAsyncComponent(() => import('@lingnet/MarkdownDoc.vue'))
const editor = defineAsyncComponent(() => import('@/components/VuePlateEditorHost'))

export interface LingnetPanelsState {
  active: LingnetTab
  visited: readonly LingnetTab[]
  hash: string
  help: string | null
}

function scopedHttp(signal: AbortSignal): HttpClient {
  async function send<T>(request: () => Promise<{ data: T }>) {
    signal.throwIfAborted()
    const response = await request()
    signal.throwIfAborted()
    return response
  }
  return {
    get: <T>(path: string, config?: Parameters<HttpClient['get']>[1]) => send(() => client.get<T>(path, { ...config, signal })),
    post: <T>(path: string, data?: unknown, config?: Parameters<HttpClient['post']>[2]) => send(() => client.post<T>(path, data, { ...config, signal })),
    put: <T>(path: string, data?: unknown, config?: Parameters<HttpClient['put']>[2]) => send(() => client.put<T>(path, data, { ...config, signal })),
    delete: <T>(path: string, config?: Parameters<HttpClient['delete']>[1]) => send(() => client.delete<T>(path, { ...config, signal })),
  }
}

export function mountLingnetPanels(
  host: HTMLElement,
  targets: { sync: HTMLElement; help: HTMLElement },
  account: AccountSession,
  signal: AbortSignal,
  initial: LingnetPanelsState,
  navigateHash: (hash: string, replace: boolean) => void,
) {
  const state = shallowRef(initial)
  const api = createApi({
    http: scopedHttp(signal), apiRoot: '/api',
    authHeaders: (): Record<string, string> => {
      signal.throwIfAborted()
      const token = account.getSnapshot().token
      return token ? { Authorization: `Bearer ${token}` } : {}
    },
  })
  const app = createApp({ render() {
    const { active, visited, hash, help } = state.value
    return [
      ...visited.map(tab => h('section', {
        key: tab,
        class: ['lingnet-panel', { 'lingnet-panel-scroll': tab === 'node' }],
        hidden: tab !== active,
      }, [tab === 'sessions' ? h(panels.sessions, { active: active === tab, routeHash: hash, onNavigate: navigateHash })
        : tab === 'collection' ? h(panels.collection, { onOpenSession: (hash: string) => navigateHash(hash, false) }) : h(panels[tab])])),
      h(Teleport, { to: targets.sync }, [h(codeSync)]),
      h(Teleport, { to: targets.help }, help === null ? [] : [h(document, { key: active, text: help, editable: false, save: async () => {} })]),
    ]
  } })
  app.provide(API_KEY, api)
  app.provide(MARKDOWN_EDITOR, editor)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.mount(host)
  return { update: (next: LingnetPanelsState) => { if (!signal.aborted) state.value = next }, unmount: () => app.unmount() }
}
