import { createApp, h, ref, shallowRef, watch } from 'vue'
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { VueEditorTabsHost } from '@/components/editor-workspace/VueEditorTabsHost'
import { VueWorkspaceMenuHost } from '@/components/editor-workspace/VueWorkspaceMenuHost'
import { dockWindowMenuItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import type { WorkbenchFrameModel, WorkbenchSurfaces } from './workbenchFrame'

/** The shared workbench widgets own layout, drag and keyboard interaction. Their content is rendered by React. */
export function mountWorkbenchFrame(host: HTMLElement, surfaces: (current: WorkbenchSurfaces) => void) {
  const model = shallowRef<WorkbenchFrameModel>()
  const conversation = ref<HTMLDivElement | null>(null)
  const navigation = ref<HTMLDivElement | null>(null)
  const execution = ref<HTMLDivElement | null>(null)
  let toggleExecution: () => void
  const app = createApp({
    setup() {
      const dock = useDockLayout('codeyun.codex.workbench.dock.v1', [
        { id: 'chats', title: '项目与聊天', icon: 'library', position: 'left', open: true },
        { id: 'execution', title: '执行详情', icon: 'document', position: 'right' },
      ])
      toggleExecution = () => dock.toggle('execution')
      watch([conversation, navigation, execution], ([conversation, navigation, execution]) => {
        surfaces({ conversation, navigation, execution })
      }, { flush: 'post' })

      return () => {
        const view = model.value
        if (!view) return null
        return [
          h(VueWorkspaceMenuHost, {
            items: [
              { id: 'chat', label: '聊天', children: [
                { id: 'new', label: '新建 CodeYun 聊天' },
                { id: 'refresh', label: '刷新会话' },
                { id: 'history', label: '历史与工时' },
              ] },
              { id: 'window', label: '窗口', children: dockWindowMenuItems(dock) },
            ],
            onSelect: (id: string) => {
              if (!executeDockWindowCommand(dock, id)) view.command(id)
            },
          }),
          h(DockWorkspace, { dock }, {
            chats: () => h('div', { ref: navigation, style: { display: 'contents' } }),
            execution: () => h('div', { ref: execution }),
            default: () => [
              h(VueEditorTabsHost, {
                tabs: view.tabs, evict: view.close, active: view.selected, label: '打开的聊天',
                onActivate: view.open, onClose: view.close, onMove: view.move,
              }, {
                actions: () => h('button', { type: 'button', class: 'tab-new', 'aria-label': '新建聊天', onClick: () => view.newChat() }, '＋'),
              }),
              h('div', { ref: conversation, class: 'codex-workbench-conversation' }),
            ],
          }),
        ]
      }
    },
  })
  app.mount(host)
  return {
    update(next: WorkbenchFrameModel) { model.value = next },
    toggleExecution: () => toggleExecution(),
    dispose: () => app.unmount(),
  }
}
