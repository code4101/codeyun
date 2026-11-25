import { createPinia, disposePinia } from 'pinia'
import { createApp, h, ref, shallowRef, watch, watchEffect } from 'vue'
import { createMemoryHistory, createRouter, type RouteLocationRaw } from 'vue-router'
import { ElLoading } from 'element-plus'
import { useNoteStore, type NoteProgramRule, type TabState } from '@/api/notes'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { contextMenuDirective } from '@/directives/contextMenu'
import { noteWorkspaceStorageKey } from '@/features/notes/noteWorkspaceTabs'
import type { RouteNavigation } from '@/router/reactRoute'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import { asyncWorkspaceComponent } from './asyncWorkspaceComponent'
import type { DiarySettings } from './diarySettings'
import NoteWorkspaceDock from './NoteWorkspaceDock.vue'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/loading/style/css'

const views = {
  calendar: asyncWorkspaceComponent(() => import('./CalendarNotes.vue'), '日历视图'),
  list: asyncWorkspaceComponent(() => import('./ListNotes.vue'), '列表视图'),
  timeline: asyncWorkspaceComponent(() => import('./TimelineNotes.vue'), '时间轴视图'),
  galaxy: asyncWorkspaceComponent(() => import('./StarNotes.vue'), '星系视图'),
} as const

const diaryOnly: NoteProgramRule[] = [{
  action: 'exclude',
  matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'mf:v4_db_storage' },
}]

export interface DiaryContentState {
  tabs: Array<Pick<TabState, 'id' | 'label' | 'closable'>>
  active: string
  windowCommands: WorkspaceMenuItem[]
  tabsHost: HTMLElement | null
  launcher: HTMLElement | null
  settingsPanel: HTMLElement | null
}

export interface DiaryContent {
  activate: (id: string) => void
  close: (id: string) => void
  move: (id: string, before: string) => void
  windowCommand: (id: string) => void
  setSettings: (value: DiarySettings) => void
  setLocation: (path: string) => void
  unmount: () => void
}

export async function mountDiaryContent(host: HTMLElement, account: AccountSession, navigation: RouteNavigation,
  owner: string, initialPath: string, initialSettings: DiarySettings, signal: AbortSignal,
  publish: (snapshot: DiaryContentState) => void,
): Promise<DiaryContent> {
  const router = createRouter({ history: createMemoryHistory(),
    routes: [{ path: '/:pathMatch(.*)*', component: { render: () => null } }] })
  const replace = router.replace.bind(router)
  await replace(initialPath)
  signal.throwIfAborted()
  const forward = (method: 'push' | 'replace', target: RouteLocationRaw) => {
    if (!signal.aborted) navigation[method](router.resolve(target).fullPath)
    return Promise.resolve(undefined)
  }
  router.push = target => forward('push', target)
  router.replace = target => forward('replace', target)

  const pinia = createPinia()
  const store = useNoteStore(pinia)
  const settings = shallowRef(initialSettings)
  const requestedTab = router.currentRoute.value.query.tab
  store.restoreWorkspace(noteWorkspaceStorageKey(owner), typeof requestedTab === 'string' ? requestedTab : 'calendar')
  let executeWindowCommand = (_id: string) => {}

  const app = createApp({
    setup() {
      const dockKey = `codeyun.notes-center.workspace.v2:${owner}`
      let saved = false
      try { saved = Boolean(localStorage.getItem(dockKey)) } catch { /* Storage is optional. */ }
      const dock = useDockLayout(dockKey, [
        { id: 'views', title: '打开视图', icon: 'view-grid', position: 'left' },
        { id: 'filters', title: '筛选', icon: 'filter', position: 'right' },
        { id: 'details', title: '节点正文', icon: 'document', position: 'right' },
        { id: 'node-tools', title: '节点工具', icon: 'wrench', position: 'right' },
        { id: 'diary-settings', title: '星图日记设置', icon: 'settings', position: 'right' },
      ])
      if (!saved) dock.resize('right', 460)
      executeWindowCommand = id => {
        if (id.startsWith('tool:')) dock.open(id.slice(5))
        else executeDockWindowCommand(dock, id)
      }
      const launcher = ref<HTMLElement | null>(null)
      const tabsHost = ref<HTMLElement | null>(null)
      const settingsPanel = ref<HTMLElement | null>(null)
      const filterTarget = ref<HTMLElement | null>(null)
      const visited = new Set<string>()
      watch(() => router.currentRoute.value.query.tab, tab => {
        if (typeof tab === 'string' && tab) store.setActiveTab(tab)
      }, { immediate: true })
      watch(() => store.activeTabId, id => {
        if (id) visited.add(id)
        const tab = id || undefined
        const current = router.currentRoute.value
        if (current.query.tab !== tab) void router.replace({ query: { ...current.query, tab }, hash: current.hash })
      }, { immediate: true })
      watchEffect(() => {
        if (!signal.aborted) publish({
          tabs: store.tabs.map(({ id, label, closable }) => ({ id, label, closable })),
          active: store.activeTabId, windowCommands: dockWindowMenuItems(dock),
          tabsHost: tabsHost.value, launcher: launcher.value, settingsPanel: settingsPanel.value,
        })
      }, { flush: 'post' })

      function renderView(tab: TabState) {
        const active = store.activeTabId === tab.id
        const base = { tabId: tab.id, filterTarget: filterTarget.value, active, lifecycleSignal: signal }
        const props = tab.type === 'calendar' ? {
          ...base, ...settings.value, workbench: true,
          dataFilterRules: diaryOnly, fixedViewFilterRules: diaryOnly,
        } : tab.type === 'planet' ? {
          ...base, targetNoteId: tab.data?.noteId, graphMode: tab.data?.mode || 'planetary',
        } : base
        const View = tab.type === 'calendar' || tab.type === 'list' || tab.type === 'timeline' ? views[tab.type] : views.galaxy
        return h('div', { key: tab.id, hidden: !active, class: 'notes-view', role: 'tabpanel', 'aria-label': tab.label }, [
          h(View, props),
        ])
      }
      return () => h(NoteWorkspaceDock, { dock, activeTabId: store.activeTabId }, {
        'content-header': () => h('div', { ref: tabsHost }),
        views: () => h('div', { ref: launcher }),
        filters: () => [
          !store.activeTabId ? h('p', { class: 'tool-hint' }, '打开视图后可在这里调整筛选。')
            : store.activeTabId === 'timeline' ? h('p', { class: 'tool-hint' }, '时间轴范围、密度和分组可在视图工具栏调整。') : null,
          h('div', { ref: filterTarget, class: 'calendar-filter-tool' }),
        ],
        'diary-settings': () => h('div', { ref: settingsPanel }),
        default: () => store.activeTabId || store.tabs.length
          ? store.tabs.filter(tab => visited.has(tab.id)).map(renderView)
          : h('div', { class: 'empty-workspace' }, [
            h('span', '暂无打开的视图'), h('button', { type: 'button', onClick: () => dock.open('views') }, '打开视图'),
          ]),
      })
    },
  })
  app.provide(accountSessionKey, account)
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return {
    activate: store.setActiveTab,
    close: store.removeTab,
    move(id, before) {
      const from = store.tabs.findIndex(tab => tab.id === id)
      if (id === before || from < 0 || !store.tabs.some(tab => tab.id === before)) return
      const [tab] = store.tabs.splice(from, 1)
      store.tabs.splice(store.tabs.findIndex(tab => tab.id === before), 0, tab!)
    },
    windowCommand: id => executeWindowCommand(id),
    setSettings: value => { settings.value = value },
    setLocation: path => { if (router.currentRoute.value.fullPath !== path) void replace(path) },
    unmount() { app.unmount(); disposePinia(pinia) },
  }
}
