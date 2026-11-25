import { createPinia, disposePinia } from 'pinia'
import { createApp, h, shallowRef, toRef, watch, watchEffect } from 'vue'
import { ElLoading, ElMessage } from 'element-plus'
import { createVueNoteRepository, noteRepositoryKey, type NoteProgramRule, type TabState } from '@/api/notes'
import type { NoteRepository } from '@/api/noteRepository'
import type { NoteNode } from '@/api/noteModel'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import { contextMenuDirective } from '@/directives/contextMenu'
import type { NoteWorkspaceState } from '@/features/notes/noteWorkspaceTabs'
import { noteWorkspaceNavigation, noteWorkspaceNavigationKey } from '@/features/notes/noteWorkspaceNavigation'
import type { RouteNavigation } from '@/router/reactRoute'
import type { AccountSession } from '@/features/account/accountSession'
import { accountSessionKey } from '@/store/userStore'
import { asyncWorkspaceComponent } from './asyncWorkspaceComponent'
import type { DiarySettings } from './diarySettings'
import { VueDiaryTimelineOutlet, type DiaryTimelineOutlet } from './VueDiaryTimelineOutlet'
import type { NoteDetailsState } from './noteDetailsState'
import { provideNoteDetailsWorkspace } from './noteDetailsWorkspace'
import type { StarGraphOutlet } from './starGraphOutlet'
import '@/directives/contextMenu.css'
import 'element-plus/es/components/message/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/loading/style/css'

const views = {
  calendar: asyncWorkspaceComponent(() => import('./CalendarNotes.vue'), '日历视图'),
  galaxy: asyncWorkspaceComponent(() => import('./StarNotesHost'), '星系视图'),
} as const

const diaryOnly: NoteProgramRule[] = [{
  action: 'exclude',
  matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'mf:v4_db_storage' },
}]

export interface DiaryContentState {
  timelines: ReadonlyMap<string, DiaryTimelineOutlet>
  graphs: ReadonlyMap<string, StarGraphOutlet>
  repository: NoteRepository
  cachedNote?: NoteNode
  listNotes: NoteNode[]
  signal: AbortSignal
  notice: (notice: HtmlEditorNotice) => void
}

export interface DiaryContent {
  setFilterTarget: (target: HTMLElement | null) => void
  setSettings: (value: DiarySettings) => void
  unmount: () => void
}

export async function mountDiaryContent(host: HTMLElement, account: AccountSession, navigation: RouteNavigation,
  owner: string, workspace: NoteWorkspaceState, details: NoteDetailsState, openDetails: (exclusive?: boolean) => void,
  currentPath: () => string, initialSettings: DiarySettings, signal: AbortSignal,
  publish: (snapshot: DiaryContentState) => void,
): Promise<DiaryContent> {
  signal.throwIfAborted()
  const pinia = createPinia()
  const store = createVueNoteRepository()
  const settings = shallowRef(initialSettings)
  const filterTarget = shallowRef<HTMLElement | null>(null)
  store.bindWorkspace(workspace)
  const activeTab = toRef(() => store.activeTabId)
  const notice = ({ kind, message }: HtmlEditorNotice) => { if (!signal.aborted) ElMessage[kind](message) }

  const app = createApp({
    setup() {
      const selection = provideNoteDetailsWorkspace(activeTab, (_open, exclusive) => openDetails(exclusive), undefined, details)
      const timelines = shallowRef(new Map<string, DiaryTimelineOutlet>())
      function publishTimeline(id: string, outlet?: DiaryTimelineOutlet) {
        if (signal.aborted) return
        const next = new Map(timelines.value)
        if (outlet) next.set(id, outlet)
        else next.delete(id)
        timelines.value = next
      }
      const graphs = shallowRef(new Map<string, StarGraphOutlet>())
      function publishGraph(id: string, outlet?: StarGraphOutlet) {
        if (signal.aborted) return
        const next = new Map(graphs.value)
        if (outlet) next.set(id, outlet)
        else next.delete(id)
        graphs.value = next
      }
      const visited = new Set<string>()
      watch(activeTab, id => { if (id) visited.add(id) }, { immediate: true })
      watch(() => selection.value.noteId, id => { if (id) void store.fetchNoteDetail(id, { silent: true }) }, { flush: 'sync' })
      watchEffect(() => {
        if (!signal.aborted) publish({
          timelines: timelines.value,
          graphs: graphs.value,
          repository: store, notice,
          cachedNote: store.getNoteById(selection.value.noteId),
          listNotes: store.tabs.some(tab => tab.id === 'list') ? store.getTabNotes('list') : [],
          signal,
        })
      }, { flush: 'post' })

      function renderView(tab: TabState) {
        const active = store.activeTabId === tab.id
        if (tab.type === 'timeline') {
          return h('div', { key: tab.id, hidden: !active, class: 'notes-view', role: 'tabpanel', 'aria-label': tab.label }, [
            h(VueDiaryTimelineOutlet, { tabId: tab.id, details, lifecycleSignal: signal, publish: publishTimeline }),
          ])
        }
        const base = { tabId: tab.id, filterTarget: filterTarget.value, active, lifecycleSignal: signal }
        const props = tab.type === 'calendar' ? {
          ...base, ...settings.value, workbench: true,
          dataFilterRules: diaryOnly, fixedViewFilterRules: diaryOnly,
        } : {
          ...base, publish: publishGraph,
          ...(tab.type === 'planet' ? { targetNoteId: tab.data?.noteId, graphMode: tab.data?.mode || 'planetary' } : {}),
        }
        const View = tab.type === 'calendar' ? views.calendar : views.galaxy
        return h('div', { key: tab.id, hidden: !active, class: 'notes-view', role: 'tabpanel', 'aria-label': tab.label }, [
          h(View, props),
        ])
      }
      return () => store.tabs.filter(tab => tab.type !== 'list' && visited.has(tab.id)).map(renderView)
    },
  })
  app.provide(accountSessionKey, account)
  app.provide(noteRepositoryKey, store)
  app.provide(noteWorkspaceNavigationKey, noteWorkspaceNavigation(navigation, currentPath, signal))
  app.directive('context-menu', contextMenuDirective)
  app.directive('loading', ElLoading.directive)
  app.use(pinia)
  app.mount(host)
  return {
    setFilterTarget: target => { filterTarget.value = target },
    setSettings: value => { settings.value = value },
    unmount() {
      app.unmount()
      store.dispose()
      disposePinia(pinia)
    },
  }
}
