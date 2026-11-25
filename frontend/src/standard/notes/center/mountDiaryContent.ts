import { createPinia, disposePinia } from 'pinia'
import { createApp, h, ref, shallowRef, watch, watchEffect } from 'vue'
import { ElLoading } from 'element-plus'
import { useNoteStore, type NoteProgramRule, type TabState } from '@/api/notes'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { contextMenuDirective } from '@/directives/contextMenu'
import { noteWorkspaceStorageKey } from '@/features/notes/noteWorkspaceTabs'
import { noteWorkspaceNavigation, noteWorkspaceNavigationKey } from '@/features/notes/noteWorkspaceNavigation'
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
  list: asyncWorkspaceComponent(() => import('./ListNotesHost'), '列表视图'),
  timeline: asyncWorkspaceComponent(() => import('./TimelineNotesHost'), '时间轴视图'),
  galaxy: asyncWorkspaceComponent(() => import('./StarNotesHost'), '星系视图'),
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

function locationTab(path: URL) {
  const [tab, duplicate] = path.searchParams.getAll('tab')
  return duplicate === undefined ? tab : undefined
}

export async function mountDiaryContent(host: HTMLElement, account: AccountSession, navigation: RouteNavigation,
  owner: string, initialPath: string, initialSettings: DiarySettings, signal: AbortSignal,
  publish: (snapshot: DiaryContentState) => void,
): Promise<DiaryContent> {
  signal.throwIfAborted()
  const path = shallowRef(initialPath)
  const location = () => new URL(path.value, window.location.origin)

  const pinia = createPinia()
  const store = useNoteStore(pinia)
  const settings = shallowRef(initialSettings)
  store.restoreWorkspace(noteWorkspaceStorageKey(owner), locationTab(location()) ?? 'calendar')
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
      watch(() => locationTab(location()), tab => {
        if (tab) store.setActiveTab(tab)
      }, { immediate: true })
      watch(() => store.activeTabId, id => {
        if (id) visited.add(id)
        const tab = id || undefined
        const current = location()
        if (signal.aborted || (locationTab(current) === tab && current.searchParams.getAll('tab').length < 2)) return
        if (tab) current.searchParams.set('tab', tab)
        else current.searchParams.delete('tab')
        navigation.replace(`${current.pathname}${current.search}${current.hash}`)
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
        } : tab.type === 'list' ? { ...base, owner } : base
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
  app.provide(noteWorkspaceNavigationKey, noteWorkspaceNavigation(navigation, () => path.value, signal))
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.use(pinia)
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
    setLocation: next => { path.value = next },
    unmount() { app.unmount(); disposePinia(pinia) },
  }
}
