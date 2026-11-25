import { createApp, h, ref, shallowRef, watch } from 'vue'
import ChevronIcon from '@lingnet/ChevronIcon.vue'
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import EditorTabs from '@/components/editor-workspace/EditorTabs.vue'
import WorkspaceMenu from '@/components/editor-workspace/WorkspaceMenu.vue'
import { dockWindowMenuItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import ResourceExplorer from '@/components/resource-explorer/ResourceExplorer.vue'
import type { ResourceNode, ResourceRow } from '@/components/resource-explorer/resourceTree'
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
          h(WorkspaceMenu, {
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
            chats: () => [
              h('div', { ref: navigation }),
              h(ResourceExplorer, {
                nodes: view.nodes, selectedId: view.selected, compactFolders: false, label: '项目与聊天',
                onOpen: (node: ResourceNode) => view.open(node.id),
                onToggle: view.toggle,
              }, {
                icon: ({ node }: { node: ResourceNode }) => node.kind === 'directory'
                  ? h('span', { class: 'tree-icon' }, h(ChevronIcon, { direction: node.expanded ? 'down' : 'right' })) : null,
                label: ({ row }: { row: ResourceRow }) => [
                  h('span', row.label), view.activeIds.has(row.id) ? h('i', { class: 'running', 'aria-label': '运行中' }) : null,
                ],
                actions: ({ node }: { node: ResourceNode }) => {
                  const projectId = view.projectIds.get(node.id)
                  if (!projectId) return null
                  const label = `在 ${node.name} 中新建会话`
                  return h('button', {
                    type: 'button', class: 'project-new', 'aria-label': label, title: label,
                    onClick: (event: MouseEvent) => { event.stopPropagation(); view.newChat(projectId) },
                    onKeydown: (event: KeyboardEvent) => event.stopPropagation(),
                  }, '＋')
                },
              }),
            ],
            execution: () => h('div', { ref: execution }),
            default: () => [
              h(EditorTabs, {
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
