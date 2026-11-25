<script setup lang="ts">
import { useUiPresentation } from '@/router/useUiPresentation'
const { showWorkbench } = useUiPresentation()
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, ref, shallowReactive, watch, watchEffect } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { buildStandaloneRouteLocation } from '@/router/standalone'
import ReaderSettingsPanel from '@/features/reader/ReaderSettingsPanel.vue'
import { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from '@/features/reader/readerTheme'
import { GraphGalleryHost, GraphTodoHost } from './GraphPanelHosts'
import type { GallerySnapshot, GalleryCommand, GalleryCanvasDrag, GalleryDrop } from './gallery'
import NodeDetailsTool from './NodeDetailsTool.vue'
import ProjectGraphEditor from './ProjectGraphEditor.vue'
import { graphBaseName, graphFileName } from './fileName'
import { createGraphLibrary, type GraphDocument, type GraphFolder, type GraphNodeDetails } from './storage'
import { referenceDetails, type NodeDocumentAction } from './documentRefs'
import { updateNoteDoc } from '@/api/notes'
import { writePlateContent } from '@/components/rich-text/plateDocument'

import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import { dockWindowMenuItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import type { GraphWorkspaceChrome } from './workspaceChrome'
import { VueEditorTabsHost } from '@/components/editor-workspace/VueEditorTabsHost'
import { VueResourceExplorerHost } from '@/components/resource-explorer/VueResourceExplorerHost'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import { graphResourceTree } from './resourceTree'
import { canManageResource, canMoveResource, resourceDestination } from './resourceOperations'

// Generic owner-global queue, shared with the standalone document page; loaded only when the pane opens.
const AgentTaskQueue = defineAsyncComponent(() => import('@/features/agent-tasks/VueAgentTaskQueueHost'))
const props = defineProps<{ signal?: AbortSignal; report?: (state: GraphWorkspaceChrome) => void }>()
const library = createGraphLibrary({ signal: props.signal })
const menuHost = ref<HTMLElement | null>(null)
const editorKey = ref('')
const graphStorage = library.storage
const changeGraphLibrary = library.change
const tabsKey = `codeyun.project-graph.tabs:${library.ownerId}`
const themeKey = `codeyun.project-graph.theme:${library.ownerId}`
const theme = ref<LibraryReaderTheme>('dark')
try { const saved = localStorage.getItem(themeKey); if (LIBRARY_READER_THEME_OPTIONS.some(option => option.value === saved)) theme.value = saved as LibraryReaderTheme } catch { /* Default dark. */ }
watch(theme, value => { try { localStorage.setItem(themeKey, value) } catch { /* Session preference. */ } })
const dock = useDockLayout(`codeyun.project-graph.dock:${library.ownerId}`, [
  { id: 'files', title: '资源管理器', icon: 'library', position: 'left', open: true },
  { id: 'gallery', title: '图库', icon: 'library', position: 'right' },
  { id: 'details', title: '正文', icon: 'document', position: 'right' },
  { id: 'agent', title: 'AI 任务队列', icon: 'agent', position: 'right' },
  { id: 'todos', title: '待办', icon: 'todo', position: 'right' },
])
const opened = ref<string[]>([])
// The user closed every tab: reopen empty rather than falling back to the first file.
const closedAll = (() => { try { return localStorage.getItem(tabsKey) === '[]' } catch { return false } })()
try { const saved = JSON.parse(localStorage.getItem(tabsKey) || '[]'); if (Array.isArray(saved)) opened.value = saved.filter((id): id is string => typeof id === 'string') } catch { /* Empty workspace. */ }
watch(opened, ids => { try { localStorage.setItem(tabsKey, JSON.stringify(ids)) } catch { /* Session remains usable. */ } }, { deep: true })
const expanded = ref(new Set<string>())
const route = useRoute(), router = useRouter()
const emptyMenus: WorkspaceMenuItem[] = [{ id: 'file', label: '文件', children: [{ id: 'newPrgAtCurrentDir', label: '新建.prg' }, { id: 'openFile', label: '导入 .prg' }] }]
const menus = ref<WorkspaceMenuItem[]>(emptyMenus)
const menuReady = ref(false)
const workspaceMenus = computed<WorkspaceMenuItem[]>(() => {
  // AI 任务队列是停靠工具视图；菜单只负责唤起，队列与规划设置都在视图内切换。
  const agentItem: WorkspaceMenuItem = { id: 'graph-ai-agent', label: 'AI 任务队列' }
  const source = mounted.value ? menus.value : emptyMenus
  const aiMenu = source.find(item => item.id === 'ai' || item.label === 'AI')
  const items = aiMenu ? source.map(item => item === aiMenu ? { ...item, children: [agentItem, ...(item.children ?? [])] } : item)
    : [...source, { id: 'graph-ai', label: 'AI', children: [agentItem] }]
  const windowItems = [...dockWindowMenuItems(dock), { id: 'open-standalone', label: '单独打开本页' }]
  const windowMenu = items.find(item => item.id === 'window')
  return windowMenu
    ? items.map(item => item === windowMenu ? { ...item, children: [...(item.children ?? []), ...windowItems] } : item)
    : [...items, { id: 'window', label: '窗口', children: windowItems }]
})
function receiveMenu(items: WorkspaceMenuItem[]) { menus.value = items; menuReady.value = true }
function selectMenu(id: string) {
  if (id === 'graph-ai-agent') { dock.open('agent'); return }
  if (executeDockWindowCommand(dock, id)) return
  if (id === 'open-standalone') {
    const target = buildStandaloneRouteLocation(route)
    if (target) window.open(router.resolve(target).href, '_blank', 'noopener,noreferrer')
    return
  }
  const host: Record<string, string> = { newPrgAtCurrentDir: 'new', openFile: 'import', openCurrentProjectFileFolder: 'files', saveFile: 'save', saveAs: 'copy', manualBackup: 'download', openAppearanceSettings: 'settings', nodeDetails: 'details', toggleFullscreen: 'fullscreen' }
  if (host[id]) menuCommand(host[id])
  else if (menuReady.value) activeEditor.value?.executeMenu(id)
}
/** Kept-alive editors (most recent first by `used`): a file switched away from stays loaded,
 * hidden and idle (no rendering or polling), so switching back shows it at once. Only presented
 * ordinary graphs are kept; collaborative ones close so presence never shows an absent user. */
const KEEP_ALIVE = 3
type EditorSlot = { id: string; key: string; title: string; used: number }
const slots = ref<EditorSlot[]>([])
const editors = shallowReactive(new Map<string, InstanceType<typeof ProjectGraphEditor>>())
let slotSequence = 0
function bindEditor(key: string, instance: unknown) {
  if (instance) editors.set(key, instance as InstanceType<typeof ProjectGraphEditor>); else editors.delete(key)
}
/** Events of a hidden editor never reach the workspace's single active state. */
const live = (key: string) => mounted.value && key === editorKey.value
function dropSlot(id: string) { slots.value = slots.value.filter(slot => slot.id !== id) }
/** Switching saves the outgoing graph in the background: the new one shows at once while the
 * kept-alive editor finishes its save, pinned (never evicted or pruned) until it succeeds. A failure
 * is reported with a way back to that graph, where the unsaved draft still is: the rule that a failed
 * save keeps the user's work holds without every switch waiting on it. */
const leaving = shallowReactive(new Map<string, Promise<void>>())
const leaveFailure = ref<{ key: string; id: string; title: string; message: string } | null>(null)
function saveInBackground(slot: EditorSlot, target: InstanceType<typeof ProjectGraphEditor>) {
  const done = target.flushBeforeLeave().then(() => { leaving.delete(slot.key); if (leaveFailure.value?.key === slot.key) leaveFailure.value = null }, reason => {
    leaveFailure.value = { key: slot.key, id: slot.id, title: slot.title, message: reason instanceof Error ? reason.message : String(reason) }
    throw reason
  })
  leaving.set(slot.key, done)
  done.catch(() => {})
}
/** A pinned editor that saved later (its own retry, or after switching back) is released. */
function slotSaved(key: string) {
  if (!leaveFailure.value || leaveFailure.value.key !== key) return
  leaving.delete(key); leaveFailure.value = null
}
/** Every background save must have succeeded before leaving the workspace or closing that tab. */
async function settleLeaving(keys = [...leaving.keys()]) { await Promise.all(keys.map(key => leaving.get(key))) }
/** Show `id` in a kept-alive editor, or a new one (`fresh` always reloads it). */
function activateEditor(id: string, fileTitle: string, fresh: boolean) {
  const previous = slots.value.find(slot => slot.key === editorKey.value)
  const keep = (slot: EditorSlot) => !!editors.get(slot.key)?.isPresented() && !documents.value.find(doc => doc.id === slot.id)?.collaborative
  if (previous && (previous.id === id || !keep(previous) || loadFailed.value)) slots.value = slots.value.filter(slot => slot !== previous)
  if (fresh) dropSlot(id)
  let slot = slots.value.find(item => item.id === id)
  if (slot && !keep(slot)) { slots.value = slots.value.filter(item => item !== slot); slot = undefined }
  if (!slot && id) { slot = { id, key: `${id}:${++slotSequence}`, title: fileTitle, used: 0 }; slots.value.push(slot) }
  if (slot) { slot.used = ++slotSequence; slot.title = fileTitle }
  const stale = slots.value.filter(item => item !== slot && !leaving.has(item.key)).sort((a, b) => b.used - a.used).slice(KEEP_ALIVE - 1)
  if (stale.length) slots.value = slots.value.filter(item => !stale.includes(item))
  editorKey.value = slot?.key ?? ''
}
const editor = computed(() => editors.get(editorKey.value))
const activeEditor = computed(() => editor.value)
const activeGallery = ref<GallerySnapshot | null>(null)
const galleryTool = ref<InstanceType<typeof GraphGalleryHost> & import('./GalleryTool').GalleryControls>()
const canvasGalleryDrag = ref<(GalleryCanvasDrag & { destination?: string }) | null>(null)
function galleryDrag(value: GalleryCanvasDrag) {
  if (busy.value || auxiliary.value.active) { galleryTool.value?.canvasDrag({ ...value, phase: 'cancel' }); canvasGalleryDrag.value = null; return }
  if (value.phase === 'move' && !dock.visible('gallery')) dock.open('gallery')
  const destination = galleryTool.value?.canvasDrag(value)
  canvasGalleryDrag.value = value.phase === 'move' ? { ...value, destination } : null
}
const galleryScope = computed(() => mounted.value ? documentId.value : '')
function receiveGallery(value: GallerySnapshot) { activeGallery.value = value }
async function galleryAction(command: GalleryCommand) {
  const target = activeEditor.value
  if (!target || auxiliary.value.active) return
  await run(async () => { await detailsTool.value?.flush(); await target.changeGallery(command) })
}
function galleryDrop(value: GalleryDrop) {
  if (value.documentId === galleryScope.value) void galleryAction({ action: 'take', itemId: value.itemId, position: value.position })
}
const auxiliary = ref<{ tabs: { id: string; title: string }[]; active: string }>({ tabs: [], active: '' })
const details = ref<GraphNodeDetails | null>(null)
const detailsTarget = ref('')
const detailsTool = ref<InstanceType<typeof NodeDetailsTool>>()
function editDetails(id: string, value: unknown[]) { editor.value?.updateDetails(id, value) }
/** Reference changes are server-side graph edits (atomic with any new document).
 * Collaborative editors receive the commit live. An ordinary editor applies the
 * same reference in place and saves: the server's three-way merge folds that
 * identical change into the committed revision, so the canvas never reloads.
 * Adopting the merge clears graph undo, which keeps the explicit undo boundary:
 * undo cannot restore an inline body beside the independent document. */
const referenceBusy = ref(false)
async function nodeDocument(nodeId: string, action: NodeDocumentAction, docId?: string) {
  // Only the body panel is inert while the reference changes (no typing can race
  // the conversion); canvas, tabs and file tree stay live and are not re-fetched.
  if (referenceBusy.value) return
  referenceBusy.value = true; error.value = ''
  try {
    await flush()
    const result = await library.nodeDocument(documentId.value, nodeId, action, docId)
    if (current.value?.collaborative) return
    editor.value?.setReference(nodeId, result.documentId && action !== 'detach' ? referenceDetails(result.documentId) : [])
    await editor.value?.flush()
  } catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
  finally { referenceBusy.value = false }
}
/** Optimistic first body: no inert pane, the user keeps typing while the server
 * allocates the node's document (idempotent per node) and the reference lands. */
/** Share the selected node's document: its own access dialog, plus the graphs that reference it. */
const shareOpen = ref(false)
const shareTarget = ref<{ documentId: string; graphs: { id: string; title: string }[] }>({ documentId: '', graphs: [] })
let shareRequest = 0
const closeDocumentShare = () => { shareOpen.value = false; shareRequest++ }
const notifyShareSaved = () => ElMessage.success('权限设置已保存')
async function openShare(documentId: string) {
  const request = ++shareRequest
  shareTarget.value = { documentId, graphs: [] }
  shareOpen.value = true
  try { const result = await library.documentGraphs(documentId); if (request === shareRequest) shareTarget.value.graphs = result.graphs }
  catch { /* The dialog still manages access; the reference list is informational. */ }
}
const pendingHost = computed(() => {
  const graphId = documentId.value
  if (!graphId || current.value?.role === 'viewer') return undefined
  return {
    graphId,
    async create(nodeId: string) {
      const result = await library.nodeDocument(graphId, nodeId, 'create')
      if (!result.documentId) throw new Error('文档创建失败')
      if (!current.value?.collaborative && documentId.value === graphId) {
        editor.value?.setReference(nodeId, referenceDetails(result.documentId)); await editor.value?.flush()
      }
      return result.documentId
    },
    async save(id: string, value: unknown[]) { await updateNoteDoc(id, { content: writePlateContent(value) }) },
  }
})
/** A save advances only its own row; the file tree is never re-fetched for it. */
function markSaved(id: string, saved?: { revision: number; updatedAt?: number }) {
  const row = documents.value.find(doc => doc.id === id)
  if (row && saved) { row.revision = saved.revision; if (saved.updatedAt) row.updatedAt = saved.updatedAt }
}
/** Downloads are portable: the saved PRG plus snapshots of readable linked documents. */
async function downloadPortable(id: string, fileTitle: string) {
  const { bytes, unavailable } = await library.portable(id)
  const url = URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: 'application/vnd.project-graph' }))
  const anchor = document.createElement('a')
  anchor.href = url; anchor.download = graphFileName(fileTitle).replace(/[\\/:*?"<>|]/g, '_'); anchor.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  if (unavailable) error.value = `已下载；${unavailable} 个关联文档没有读取权限，未包含其正文`
}
const documentId = computed(() => typeof route.query.doc === 'string' ? route.query.doc : '')
const title = ref(''), documents = ref<GraphDocument[]>([]), folders = ref<GraphFolder[]>([])
const loadFailed = ref(false), folderId = ref(''), error = ref(''), busy = ref(false), mounted = ref(false)
const input = ref<HTMLInputElement>()
const dialog = ref(''), name = ref(''), targetFolder = ref('')
const explorerSelection = ref<ResourceNode[]>([]), operationNodes = ref<ResourceNode[]>([])
const clipboard = ref<{ action: 'move' | 'copy'; nodes: ResourceNode[] } | null>(null)
const cutIds = computed(() => clipboard.value?.action === 'move' ? clipboard.value.nodes.map(node => node.id) : [])
const contextMenu = ref<{ x: number; y: number; folder: boolean; document?: GraphDocument; tab?: boolean } | null>(null)
const contextElement = ref<HTMLElement>()
async function showContext(event: MouseEvent, id?: string, doc?: GraphDocument, tab = false) {
  if (busy.value) return
  if (!tab) folderId.value = id ?? doc?.folderId ?? ''
  contextMenu.value = { x: event.clientX, y: event.clientY, folder: id !== undefined && !!id, document: doc, tab }
  await nextTick()
  const bounds = contextElement.value?.getBoundingClientRect()
  if (bounds && contextMenu.value) {
    contextMenu.value.x = Math.max(8, Math.min(event.clientX, window.innerWidth - bounds.width - 8))
    contextMenu.value.y = Math.max(8, Math.min(event.clientY, window.innerHeight - bounds.height - 8))
    contextElement.value?.querySelector('button')?.focus()
  }
}
function tabContext(event: MouseEvent, id: string) {
  const doc = documents.value.find(item => item.id === id)
  if (!doc) return
  event.preventDefault()
  void showContext(event, undefined, doc, true)
}
/** A personal camera preference; resetting an inactive tab needs no document load. */
function viewStateKey(id: string) { return `codeyun.project-graph.view:${library.ownerId}:${id}` }
async function resetView() {
  const doc = contextMenu.value?.document
  if (!doc) return
  await run(async () => {
    if (doc.id === documentId.value && mounted.value) activeEditor.value?.resetView()
    else localStorage.removeItem(viewStateKey(doc.id))
  })
}
function contextKeys(event: KeyboardEvent) {
  if (event.key === 'Escape' || event.key === 'Tab') { contextMenu.value = null; return }
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const items = Array.from(contextElement.value?.querySelectorAll('button') ?? [])
  const index = items.indexOf(document.activeElement as HTMLButtonElement)
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? items.length - 1 : (index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length
  items[next]?.focus()
}
const current = computed(() => documents.value.find(item => item.id === documentId.value))
const agentQueue = ref<{ reload: () => Promise<void> }>()
const organizationMessage = ref('')
async function organizeDocument() {
  const tool = detailsTool.value
  if (!tool?.canOrganize || tool.organizing) return
  organizationMessage.value = ''
  try {
    const result = await tool.organize()
    organizationMessage.value = result.changed ? `已整理 ${result.organized} 条${result.skipped ? `，跳过 ${result.skipped} 条` : ''}` : '文档已整齐，无需修改'
  } catch (reason) { organizationMessage.value = reason instanceof Error ? reason.message : String(reason) }
}
const shareDocument = ref<GraphDocument>()
const closeGraphShare = () => { shareDocument.value = undefined }
const currentTabId = documentId
function ensureDocumentTab(id: string) { if (id && !opened.value.includes(id)) opened.value.push(id) }
const fileTabs = computed(() => opened.value.map(id => ({ id, title: graphFileName(documents.value.find(doc => doc.id === id)?.title ?? (id === documentId.value ? title.value : id)) })))
const settingsActive = ref(false)
const selectionKey = `codeyun.project-graph.selection:${library.ownerId}`
let restoredSelection: { active?: string; document?: string } = {}
try {
  const saved = JSON.parse(localStorage.getItem(selectionKey) || 'null')
  if (saved && typeof saved === 'object' && !Array.isArray(saved)) restoredSelection = saved
} catch { /* 无有效历史时使用默认标签。 */ }
let selectionReady = false
watch([currentTabId, settingsActive], () => {
  if (!selectionReady) return
  try { localStorage.setItem(selectionKey, JSON.stringify({ active: settingsActive.value ? 'view:settings' : currentTabId.value, document: currentTabId.value })) } catch { /* 会话仍可使用。 */ }
}, { flush: 'sync' })
function openSettings() { settingsActive.value = true }
const tabs = computed(() => [
  ...fileTabs.value,
  ...auxiliary.value.tabs.map(tab => ({ ...tab, id: `aux:${tab.id}` })),
  ...(settingsActive.value ? [{ id: 'view:settings', title: '设置' }] : []),
])
const tree = computed(() => graphResourceTree(folders.value, documents.value, expanded.value))
function toggleFolders(nodes: ResourceNode[], expand: boolean) {
  for (const node of nodes) { if (expand) expanded.value.add(node.id); else expanded.value.delete(node.id) }
  folderId.value = nodes[nodes.length - 1]?.id.slice(7) ?? ''
}
function openNode(node: ResourceNode) { const doc = documents.value.find(doc => `file:${doc.id}` === node.id); if (doc) void open(doc) }
function canDragFile(node: ResourceNode) {
  return !busy.value && canManageResource(node, documents.value, folders.value)
}
function canDropFile(source: ResourceNode, target: ResourceNode | null) {
  return !busy.value && canMoveResource(source, target, documents.value, folders.value)
}
/** One library transaction for drag, cut/paste or deletion; preserve open canvases. */
async function operateSelection(action: 'move' | 'copy' | 'delete', nodes: ResourceNode[], destination = '') {
  await run(async () => {
    await flush()
    const result = await library.operate(action, nodes.map(node => node.id.slice(node.kind === 'directory' ? 7 : 5)), destination)
    await refreshList()
    if (action === 'delete') {
      opened.value = opened.value.filter(id => !result.ids.includes(id))
      if (result.ids.includes(documentId.value)) {
        const next = documents.value.find(doc => opened.value.includes(doc.id))
        await mountDocument(next?.id ?? '', next?.title ?? '')
      }
      if (!folders.value.some(folder => folder.id === folderId.value)) folderId.value = ''
    } else if (action === 'move') {
      folderId.value = documents.value.find(doc => doc.id === documentId.value)?.folderId ?? folderId.value
    }
    let parent = destination
    while (parent) {
      expanded.value.add(`folder:${parent}`)
      parent = folders.value.find(folder => folder.id === parent)?.parentId ?? ''
    }
    clipboard.value = action === 'move' || action === 'delete' ? null : clipboard.value
    dialog.value = ''
  })
}
async function moveFile(sources: ResourceNode[], target: ResourceNode | null) {
  if (!sources.length || !sources.every(source => canDropFile(source, target))) return
  await operateSelection('move', sources, resourceDestination(target, documents.value))
}
function selectResources(nodes: ResourceNode[]) {
  explorerSelection.value = nodes
  if (!nodes.length) folderId.value = ''
  if (nodes.length === 1) folderId.value = resourceDestination(nodes[0]!, documents.value)
}
function explorerCommand(command: string, nodes = explorerSelection.value, target: ResourceNode | null = null) {
  if (busy.value) return
  contextMenu.value = null
  if (command === 'cancel') { clipboard.value = null; return }
  if (command === 'paste') {
    if (clipboard.value) void operateSelection(clipboard.value.action, clipboard.value.nodes, target ? resourceDestination(target, documents.value) : folderId.value)
    return
  }
  if (command === 'new-file' || command === 'new-folder') { ask(command === 'new-file' ? 'new' : 'folder'); return }
  if (!nodes.length) return
  if (command !== 'copy' && !nodes.every(node => canManageResource(node, documents.value, folders.value))) return
  if (command === 'cut' || command === 'copy') { clipboard.value = { action: command === 'cut' ? 'move' : 'copy', nodes }; return }
  if (command === 'rename' && nodes.length === 1) {
    operationNodes.value = nodes
    name.value = nodes[0]!.kind === 'file' ? graphBaseName(nodes[0]!.name) : nodes[0]!.name
    dialog.value = 'explorer-rename'
  } else if (command === 'delete') { operationNodes.value = nodes; dialog.value = 'explorer-delete' }
  else if (command === 'move') { operationNodes.value = nodes; targetFolder.value = folderId.value; dialog.value = 'explorer-move' }
}
function treeContext(event: MouseEvent, node: ResourceNode, selection: ResourceNode[]) {
  event.preventDefault(); event.stopPropagation()
  explorerSelection.value = selection
  if (node.kind === 'directory') void showContext(event, node.id.slice(7))
  else void showContext(event, undefined, documents.value.find(doc => `file:${doc.id}` === node.id))
}
function activateTab(id: string) {
  if (id === 'view:settings') { settingsActive.value = true; return }
  settingsActive.value = false
  if (id.startsWith('aux:')) { activeEditor.value?.focusAuxiliary(id.slice(4)); return }
  const doc = documents.value.find(doc => doc.id === id); if (doc) void open(doc)
}
function moveTab(id: string, before: string) {
  if (id === before) return
  const remaining = opened.value.filter(item => item !== id)
  const index = remaining.indexOf(before)
  if (!opened.value.includes(id) || index < 0) return
  remaining.splice(index, 0, id); opened.value = remaining
}
const closing = ref<string[]>([])
function dropTab(id: string) { opened.value = opened.value.filter(item => item !== id) }
/** Close intent is frozen to `id` and the editor showing it. An inactive tab has
 * no mounted editor and closes at once; the active one waits for other work,
 * then flushes only what can hold authored content (details draft + a presented
 * canvas). A failed save keeps the tab and its draft. */
async function closeTab(id: string) {
  if (id === 'view:settings') { settingsActive.value = false; return }
  if (id.startsWith('aux:')) { activeEditor.value?.closeAuxiliary(id.slice(4)); return }
  if (id !== currentTabId.value) {
    try { await settleLeaving(slots.value.filter(slot => slot.id === id).map(slot => slot.key)) }
    catch (reason) { error.value = `「${leaveFailure.value?.title ?? ''}」未保存，标签未关闭：${reason instanceof Error ? reason.message : String(reason)}`; return }
    dropTab(id); return
  }
  if (closing.value.includes(id)) return
  closing.value = [...closing.value, id]
  try {
    while (busy.value) await new Promise<void>(resolve => { const stop = watch(busy, value => { if (!value) { stop(); resolve() } }) })
    // Another action switched documents meanwhile; that switch already flushed it.
    if (id !== currentTabId.value) { dropTab(id); return }
    const target = editor.value
    await run(async () => {
      await flushForLeave(mounted.value ? target : undefined)
      if (!opened.value.includes(id)) return
      const index = opened.value.indexOf(id)
      dropTab(id)
      if (id !== currentTabId.value || editor.value !== target) return
      const nextId = opened.value[Math.max(0, Math.min(index, opened.value.length - 1))]
      const next = documents.value.find(doc => doc.id === nextId); await mountDocument(next?.id ?? '', next?.title ?? '')
    })
  } finally { closing.value = closing.value.filter(item => item !== id) }
}
const folderRows = computed(() => {
  const result: (GraphFolder & { depth: number })[] = []
  const walk = (parent: string, depth: number) => {
    for (const folder of folders.value.filter(item => item.parentId === parent).sort((a, b) => a.title.localeCompare(b.title))) {
      result.push({ ...folder, depth }); walk(folder.id, depth + 1)
    }
  }
  walk('', 0); return result
})
function folderPath(id: string): string {
  const folder = folders.value.find(item => item.id === id)
  return folder ? `${folderPath(folder.parentId)} / ${folder.title}` : '文件'
}
async function refreshList() {
  const result = await library.list(); documents.value = result.documents; folders.value = result.folders
}
async function run(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true; contextMenu.value = null; error.value = ''
  try { await action() } catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
  finally { busy.value = false }
}
async function flush() { await detailsTool.value?.flush(); if (mounted.value) await editor.value?.flush() }
/** Leaving the current canvas (close/switch/route leave): a loading or
 * failed-startup editor holds no authored content and must not block for its
 * boot; a presented one saves, and a real failure keeps the user here. */
async function flushForLeave(target = mounted.value ? editor.value : undefined) {
  await detailsTool.value?.flush()
  await target?.flushBeforeLeave()
}
/** `detailsTarget` keeps the body panel on that object after reopening. */
async function mountDocument(id: string, fileTitle: string, target = '', fresh = false) {
  detailsTarget.value = target
  activeGallery.value = null
  canvasGalleryDrag.value = null
  auxiliary.value = { tabs: [], active: '' }
  details.value = null
  settingsActive.value = false
  menuReady.value = false
  // The same document again means reopen (reload, rename, mode change): never reuse its editor.
  activateEditor(id, fileTitle, fresh || id === documentId.value)
  loadFailed.value = false
  await router.replace({ query: { ...route.query, doc: id || undefined }, hash: route.hash })
  if (id) ensureDocumentTab(id)
  title.value = fileTitle; mounted.value = !!id
  await nextTick()
}
// Closed tabs and deleted or collaborative files leave no hidden editor behind.
watch([opened, documents], () => {
  const kept = slots.value.filter(slot => slot.key === editorKey.value || leaving.has(slot.key)
    || (opened.value.includes(slot.id) && documents.value.some(doc => doc.id === slot.id && !doc.collaborative)))
  if (kept.length !== slots.value.length) slots.value = kept
}, { deep: true })
async function open(doc: GraphDocument) {
  if (doc.id === documentId.value) { activeEditor.value?.focusAuxiliary(''); return }
  await run(async () => {
    const from = slots.value.find(slot => slot.key === editorKey.value), target = editor.value
    // Only a presented ordinary graph stays kept alive (see activateEditor); anything else saves first.
    if (mounted.value && from && target?.isPresented() && !current.value?.collaborative && !loadFailed.value) {
      await detailsTool.value?.flush()
      saveInBackground(from, target)
    } else await flushForLeave()
    const failed = leaveFailure.value?.id === doc.id ? leaveFailure.value : null
    await mountDocument(doc.id, doc.title)
    // Back on a graph whose background save failed: its draft is here; the usual retry applies.
    if (failed) { leaveFailure.value = null; leaving.delete(failed.key); error.value = failed.message }
  })
}
function ask(kind: string) {
  contextMenu.value = null; dialog.value = kind
  name.value = kind === 'rename' ? graphBaseName(title.value) : kind === 'rename-folder' ? folders.value.find(item => item.id === folderId.value)?.title ?? '' : kind === 'new' ? '未命名图' : kind === 'copy' ? `${graphBaseName(title.value)} 副本` : '新建文件夹'
  targetFolder.value = current.value?.folderId ?? ''
}
/** Bind commands to the right-clicked file, not whichever editor was open. */
async function fileAction(kind: string) {
  const doc = contextMenu.value?.document
  if (!doc) return
  contextMenu.value = null
  if (kind === 'share') { shareDocument.value = doc; return }
  if (kind === 'collaborate' || kind === 'stop-collaboration') {
    await run(async () => {
      await flush()
      // Closing our socket before disabling also lets the server check that no
      // other collaborator is still editing before materializing an ordinary PRG.
      dropSlot(doc.id); mounted.value = false; await nextTick()
      try { await library.setCollaborative(doc.id, kind === 'collaborate') }
      finally { await refreshList(); await mountDocument(doc.id, doc.title) }
    })
    return
  }
  if (kind === 'download') {
    await run(async () => { if (doc.id === documentId.value) await flush(); await downloadPortable(doc.id, doc.title) })
    return
  }
  if (doc.id === documentId.value) { ask(kind); return }
  await run(async () => {
    await flushForLeave()
    await mountDocument(doc.id, doc.title)
    ask(kind)
  })
}
async function submit() {
  if (dialog.value === 'explorer-delete') { await operateSelection('delete', operationNodes.value); return }
  if (dialog.value === 'explorer-move') { await operateSelection('move', operationNodes.value, targetFolder.value); return }
  if (dialog.value === 'explorer-rename') {
    const node = operationNodes.value[0]!
    const text = node.kind === 'file' ? graphBaseName(name.value) : name.value.trim()
    if (!text) return
    await run(async () => {
      const id = node.id.slice(node.kind === 'directory' ? 7 : 5)
      if (node.kind === 'directory') {
        const folder = folders.value.find(item => item.id === id)!
        await changeGraphLibrary({ type: 'folder', folder: { ...folder, title: text } })
      } else {
        await flush()
        await changeGraphLibrary({ type: 'document', id, title: text })
        if (id === documentId.value) title.value = text
      }
      await refreshList(); dialog.value = ''
    })
    return
  }
  const kind = dialog.value, text = ['new', 'copy', 'rename'].includes(kind) ? graphBaseName(name.value) : name.value.trim()
  if (!text && !['move', 'delete', 'delete-folder'].includes(kind)) return
  await run(async () => {
    if (kind === 'folder' || kind === 'rename-folder') {
      const existing = folders.value.find(item => item.id === folderId.value)
      await changeGraphLibrary({ type: 'folder', folder: { id: kind === 'folder' ? '' : folderId.value, title: text, parentId: kind === 'folder' ? folderId.value : existing?.parentId ?? '' } })
    } else if (kind === 'delete-folder') {
      const parent = folders.value.find(item => item.id === folderId.value)?.parentId ?? ''
      await changeGraphLibrary({ type: 'remove-folder', id: folderId.value }); folderId.value = parent
    } else {
      await flush()
      if (kind === 'new' || kind === 'copy') {
        const doc = kind === 'copy' ? await library.copy(documentId.value, text, folderId.value) : await library.create(text, undefined, folderId.value)
        await mountDocument(doc.id, doc.title); await flush()
      } else if (kind === 'rename') {
        await changeGraphLibrary({ type: 'document', id: documentId.value, title: text })
        await mountDocument(documentId.value, text)
      } else if (kind === 'move') {
        await changeGraphLibrary({ type: 'document', id: documentId.value, folderId: targetFolder.value })
        folderId.value = targetFolder.value
      } else if (kind === 'delete') {
        const tabId = currentTabId.value
        await changeGraphLibrary({ type: 'document', id: documentId.value, remove: true })
        await refreshList()
        const index = opened.value.indexOf(tabId)
        opened.value = opened.value.filter(id => id !== tabId)
        const nextId = opened.value[Math.max(0, Math.min(index, opened.value.length - 1))]
        const next = documents.value.find(doc => doc.id === nextId); await mountDocument(next?.id ?? '', next?.title ?? '')
      }
    }
    await refreshList(); dialog.value = ''
  })
}
async function importDocument(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (!file) return
  await run(async () => {
    await flushForLeave()
    const doc = await library.create(graphBaseName(file.name), new Uint8Array(await file.arrayBuffer()), folderId.value, true)
    await refreshList(); await mountDocument(doc.id, doc.title)
  })
  if (input.value) input.value.value = ''
}
// Same actions as the explorer and dock tools; the iframe never writes files itself.
function menuCommand(command: string) {
  if (busy.value) return
  if (command === 'settings') openSettings()
  else if (['files', 'details'].includes(command)) dock.open(command)
  else if (['new', 'copy'].includes(command)) ask(command)
  else if (command === 'import') input.value?.click()
  else if (command === 'save') void run(flush)
  else if (command === 'download') void run(async () => { await flush(); await downloadPortable(documentId.value, title.value) })
  else if (command === 'fullscreen') void run(async () => {
    if (document.fullscreenElement) await document.exitFullscreen()
    else await document.documentElement.requestFullscreen()
  })
}
/** `?node=<id>` (a todo opened in a new tab): select and centre it once the canvas reports in. */
let pendingFocus = typeof route.query.node === 'string' ? route.query.node : ''
watch(() => route.query.node, value => { if (typeof value === 'string' && value) { pendingFocus = value; editor.value?.focusNode(value) } })
function onStatus(value: string) {
  if (value === 'saved') error.value = ''
  if (pendingFocus && editor.value) { editor.value.focusNode(pendingFocus); pendingFocus = '' }
  warmDocumentEditor()
}
// Warm the document editor chunk (~270 KB) after the first canvas shows (status precedes it), so it
// never competes with the canvas plugin for bandwidth; an empty workspace warms it after a while.
let warmed = false
const editorWarm = ref(false)
function warmDocumentEditor() {
  if (warmed) return
  warmed = true
  const warm = () => {
    editorWarm.value = true
    detailsTool.value?.warm()
    void import('./LinkedDocumentPanel.vue').catch(() => {})
  }
  'requestIdleCallback' in window ? window.requestIdleCallback(warm, { timeout: 5000 }) : setTimeout(warm, 2000)
}
let warmTimer: ReturnType<typeof setTimeout> | undefined
onMounted(() => { warmTimer = setTimeout(warmDocumentEditor, 15000) })
onBeforeUnmount(() => clearTimeout(warmTimer))
// Serve the page/iframe HTML shells from cache on the next visit (see public/pgraph-sw.js).
onMounted(() => { if (import.meta.env?.PROD && 'serviceWorker' in navigator) navigator.serviceWorker.register('/pgraph-sw.js').catch(() => undefined) })
onMounted(() => run(async () => {
  // An explicit link reads and boots its editor while the file list loads (one list request).
  const early = documentId.value
  if (early) { activateEditor(early, '', true); ensureDocumentTab(early); mounted.value = true }
  const listing = await library.list()
  const migrated = await library.migrateBrowser(listing) ?? {}
  if (!opened.value.length) {
    try {
      const saved = JSON.parse(localStorage.getItem(tabsKey) || '[]')
      if (Array.isArray(saved)) opened.value = saved.filter((id): id is string => typeof id === 'string')
    } catch { /* Empty workspace. */ }
  }
  if (Object.keys(migrated).length) await refreshList()
  else { documents.value = listing.documents; folders.value = listing.folders }
  opened.value = opened.value.filter(id => documents.value.some(doc => doc.id === id))
  // 显式链接优先；普通入口恢复上次活动标签，失效标签回退到有效资源。
  const explicitDocument = !!documentId.value
  const savedDocument = typeof restoredSelection.document === 'string' && opened.value.includes(restoredSelection.document) ? restoredSelection.document : ''
  const initialDocument = documentId.value || savedDocument || opened.value[0]
  selectionReady = true
  const doc = documents.value.find(item => item.id === (migrated[initialDocument ?? ''] ?? initialDocument)) ?? documents.value.find(item => item.id === opened.value[0]) ?? (closedAll ? undefined : documents.value[0])
  if (doc) {
    folderId.value = doc.folderId ?? ''
    let parent = folderId.value
    while (parent && !expanded.value.has(`folder:${parent}`)) { expanded.value.add(`folder:${parent}`); parent = folders.value.find(folder => folder.id === parent)?.parentId ?? '' }
    const started = slots.value.find(slot => slot.key === editorKey.value)
    if (started && started.id === doc.id && !doc.collaborative) { started.title = title.value = doc.title; ensureDocumentTab(doc.id) }
    else await mountDocument(doc.id, doc.title, '', true)
  } else if (early) await mountDocument('', '')
  if (!explicitDocument && restoredSelection.active === 'view:settings') openSettings()
}))
async function prepareNavigation() {
  try { await flushForLeave(); await settleLeaving(); return true }
  catch (reason) { if (!props.signal?.aborted) error.value = String(reason); return false }
}

async function synchronizeDocument() {
  const id = documentId.value
  if (props.signal?.aborted || (slots.value.find(slot => slot.key === editorKey.value)?.id ?? '') === id) return
  const target = documents.value.find(doc => doc.id === id)
  await mountDocument(id, target?.title ?? '')
}

const refreshMenu = () => activeEditor.value?.refreshMenu()
watchEffect(() => {
  if (!props.signal?.aborted) props.report?.({ menuHost: menuHost.value, items: workspaceMenus.value,
    busy: busy.value || (mounted.value && !menuReady.value), refresh: refreshMenu, select: selectMenu,
    sharing: shareDocument.value && {
      documentId: shareDocument.value.id, title: shareDocument.value.title, library, onClose: closeGraphShare,
    },
    documentSharing: shareOpen.value ? {
      noteRef: shareTarget.value.documentId, graphs: shareTarget.value.graphs, onClose: closeDocumentShare, onSaved: notifyShareSaved,
    } : undefined })
}, { flush: 'post' })

defineExpose({ prepareNavigation, synchronizeDocument })
const dialogTitles: Record<string, string> = { new: '新建.prg', folder: '新建文件夹', rename: '重命名', 'rename-folder': '重命名文件夹', 'delete-folder': '删除文件夹', move: '移动到', copy: '另存为副本', delete: '删除图文件', 'explorer-rename': '重命名', 'explorer-delete': '删除所选资源', 'explorer-move': '移动到' }
</script>

<template>
  <main class="graph-workspace library-reader-theme-dialog" :class="`is-reader-theme-${theme}`" :aria-busy="busy">
    <Teleport to="body"><div v-if="canvasGalleryDrag" class="gallery-drag-preview" :class="{ accepted: canvasGalleryDrag.destination }" :style="{ left: `${canvasGalleryDrag.x + 16}px`, top: `${canvasGalleryDrag.y + 16}px` }"><strong>{{ canvasGalleryDrag.title }}</strong><small>{{ canvasGalleryDrag.destination ? `移入 ${canvasGalleryDrag.destination}` : '拖入图库分组' }}</small></div></Teleport>
    <div v-show="showWorkbench" ref="menuHost" class="graph-menu-host" />
    <DockWorkspace :dock="dock" :content-only="!showWorkbench">
      <template #files>
        <div class="graph-files" v-context-menu.prevent="($event: MouseEvent) => showContext($event)">
          <VueResourceExplorerHost :nodes="tree" :selected-id="`file:${documentId}`" multi-select :cut-ids="cutIds" :can-drag="canDragFile" :can-drop="canDropFile" @selection="selectResources" @command="explorerCommand" @move="moveFile" @open="openNode" @toggle="toggleFolders" @contextmenu="treeContext" />
        </div>
      </template>
      <template #gallery-actions>
        <button class="gallery-header-action" title="搜索子图" aria-label="搜索子图" :aria-pressed="galleryTool?.searchOpen" @click="galleryTool?.toggleSearch()"><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg></button>
        <button class="gallery-header-action" title="添加分组" aria-label="添加分组" :aria-pressed="galleryTool?.creating" :disabled="!galleryTool || galleryTool.locked" @click="galleryTool?.toggleCreate()"><svg viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></svg></button>
      </template>
      <template #gallery>
        <GraphGalleryHost ref="galleryTool" :state="activeGallery" :scope="galleryScope" :disabled="busy || !mounted || !!auxiliary.active" @command="galleryAction" @item-drag="value => activeEditor?.previewGalleryItem(value)" />
      </template>
      <!-- One header line, no visible "正文" title: [mode] #number (link; sharing lives on the document page) …… times. -->
      <template #details-title>
        <button v-if="details && detailsTool?.canEdit" type="button" class="details-mode" :aria-pressed="detailsTool.editing" :disabled="detailsTool.switching" :title="detailsTool.editing ? '点击切换到阅读模式' : '点击切换到编辑模式'" @click="detailsTool.toggleMode()">{{ detailsTool.editing ? '编辑模式' : '阅读模式' }}</button>
        <a v-if="details && detailsTool?.documentId" class="details-ref" :href="router.resolve(`/doc/${encodeURIComponent(detailsTool.documentId)}`).href" target="_blank" rel="noopener" title="打开文档">#{{ detailsTool.documentId }}</a>
        <button v-else-if="details && detailsTool?.canPromote" type="button" class="details-ref" title="旧版内嵌正文：完整移入一个新的独立文档，节点改为引用它" @click="detailsTool.promote()">转为独立文档</button>
        <small v-if="details && detailsTool && !detailsTool.canEdit" class="details-readonly">只读</small>
        <button v-if="details && detailsTool?.canShare" type="button" class="gallery-header-action details-share" title="分享文档" aria-label="分享文档" @click="openShare(detailsTool.documentId!)"><svg viewBox="0 0 24 24"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/></svg></button>
      </template>
      <template #details-actions>
        <span v-if="details && detailsTool?.editing" class="details-times"><time :title="`创建时间 ${detailsTool.timeTitle(detailsTool.times.createdAt)}`">创建 {{ detailsTool.timeLabel(detailsTool.times.createdAt) }}</time><time :title="`编辑时间 ${detailsTool.timeTitle(detailsTool.times.updatedAt)}`">编辑 {{ detailsTool.timeLabel(detailsTool.times.updatedAt) }}</time></span>
      </template>
      <template #agent-actions>
        <button v-if="agentQueue" class="gallery-header-action" title="刷新任务队列" aria-label="刷新任务队列" @click="agentQueue.reload()"><svg viewBox="0 0 24 24"><path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5"/></svg></button>
      </template>
      <template #todos>
        <GraphTodoHost :graph-id="documentId" :request="library.agentView" :read-only="!current || current.role === 'viewer'"
          :href="nodeId => router.resolve({ path: '/notes/project-graph', query: { doc: documentId, node: nodeId } }).href" :locate="id => editor?.focusNode(id)" />
      </template>
      <template #agent>
        <div class="agent-pane">
          <div class="organization-action"><button type="button" :disabled="!detailsTool?.canOrganize || detailsTool?.organizing" @click="organizeDocument">{{ detailsTool?.organizing ? '正在整理…' : '整理当前文档' }}</button><span v-if="organizationMessage" role="status">{{ organizationMessage }}</span><span v-else class="muted">{{ detailsTool?.canOrganize ? '按编号收拢详情，可撤销' : '需选中文档并进入编辑模式' }}</span></div>
          <AgentTaskQueue ref="agentQueue" :document-id="detailsTool?.documentId ?? null" />
        </div>
      </template>
      <template #details>
        <NodeDetailsTool :key="documentId" ref="detailsTool" :warm-editor="editorWarm" :inert="referenceBusy || undefined" :pending-host="pendingHost" :node="details" :read-only="current?.role === 'viewer'" @change="editDetails" @document="nodeDocument" />
      </template>
      <VueEditorTabsHost v-show="showWorkbench" :tabs="tabs" :evict="closeTab" :eviction-paused="busy" :active="settingsActive ? 'view:settings' : auxiliary.active ? `aux:${auxiliary.active}` : currentTabId" @activate="activateTab" @close="closeTab" @move="moveTab" @contextmenu="tabContext" />
      <div v-if="leaveFailure && leaveFailure.id !== documentId" class="error" role="alert">「{{ leaveFailure.title }}」未保存：{{ leaveFailure.message }} <button @click="() => { const doc = documents.find(item => item.id === leaveFailure?.id); if (doc) void open(doc) }">切回该图</button></div>
      <div v-if="error" class="error" role="alert">{{ error }} <button v-if="mounted && loadFailed" @click="run(() => mountDocument(documentId, title))">重新打开</button><button v-if="mounted && !loadFailed" @click="run(flush)">重试保存</button><button v-if="mounted && !loadFailed" title="本地未保存草稿；关联文档只保留引用，不含其正文（文档正文由文档自身保存）" @click="activeEditor?.exportDocument()">下载本地草稿（仅含文档引用）</button><button v-if="mounted && !loadFailed" title="最后保存的版本，含可读关联文档的快照" @click="run(() => downloadPortable(documentId, title))">下载已保存版本（含文档）</button></div>
      <div v-show="!settingsActive" class="canvas">
        <div v-for="slot in slots" :key="slot.key" class="editor-slot" :class="{ parked: !live(slot.key) }">
          <ProjectGraphEditor :ref="instance => bindEditor(slot.key, instance)" :active="live(slot.key)" :document-id="slot.id" :title="slot.title" :storage="graphStorage" :view-state-key="viewStateKey(slot.id)" :gallery-active="dock.visible('gallery')" :details-active="dock.visible('details')" :details-target="live(slot.key) ? detailsTarget : ''"
            @gallery="value => live(slot.key) && receiveGallery(value)" @gallery-drag="value => live(slot.key) && galleryDrag(value)" @gallery-drop="value => live(slot.key) && galleryDrop(value)"
            @auxiliary="value => { if (live(slot.key)) auxiliary = value }" @menu="value => live(slot.key) && receiveMenu(value)" @command="value => live(slot.key) && menuCommand(value)"
            @details="value => { if (live(slot.key)) details = value }" @status="value => live(slot.key) && onStatus(value)" @error="value => { if (live(slot.key)) error = value }" @error-cleared="value => { if (live(slot.key) && error === value) error = '' }"
            @load-failed="() => { if (live(slot.key)) loadFailed = true }" @saved="value => { markSaved(slot.id, value); slotSaved(slot.key) }" />
        </div>
        <div v-if="!mounted" class="welcome"><div class="welcome-icon">◇</div><h2>从一张图开始</h2><p>把想法连接起来，给每个节点写下正文。</p><button class="primary" :disabled="busy" @click="ask('new')">新建.prg</button><button :disabled="busy" @click="input?.click()">导入 .prg</button></div>
        <div v-if="busy" class="busy">正在处理…</div>
      </div>
      <div v-if="settingsActive" class="graph-settings"><ReaderSettingsPanel :theme="theme" appearance-label="外观" theme-description="画布与正文共用此主题。" @theme="theme = $event" /></div>
    </DockWorkspace>
    <input ref="input" type="file" accept=".prg" hidden @change="importDocument">
    <template v-if="contextMenu">
      <div class="menu-dismiss" @pointerdown="contextMenu = null" @contextmenu.prevent="contextMenu = null"></div>
      <div ref="contextElement" class="menu-items library-context" role="menu" aria-label="文件区菜单" :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }" @keydown="contextKeys" @contextmenu.prevent>
        <button v-if="contextMenu.document" role="menuitem" :disabled="contextMenu.document.id === documentId && !menuReady" @click="resetView">重置比例与位置</button>
        <template v-if="!contextMenu.tab">
          <button role="menuitem" @click="ask('new')">新建.prg</button>
          <button role="menuitem" @click="ask('folder')">新建文件夹</button>
          <button role="menuitem" @click="contextMenu = null; input?.click()">导入 .prg</button>
          <button role="menuitem" :disabled="!clipboard" @click="explorerCommand('paste')">粘贴 <small>Ctrl+V</small></button>
          <template v-if="contextMenu.document || contextMenu.folder">
            <hr>
            <button role="menuitem" :disabled="!explorerSelection.length || !explorerSelection.every(canDragFile)" @click="explorerCommand('cut')">剪切 <small>Ctrl+X</small></button>
            <button role="menuitem" @click="explorerCommand('copy')">复制 <small>Ctrl+C</small></button>
            <button role="menuitem" :disabled="explorerSelection.length !== 1 || !explorerSelection.every(canDragFile)" @click="explorerCommand('rename')">重命名 <small>F2</small></button>
            <button role="menuitem" :disabled="!explorerSelection.length || !explorerSelection.every(canDragFile)" @click="explorerCommand('move')">移动到…</button>
            <button role="menuitem" class="danger" :disabled="!explorerSelection.length || !explorerSelection.every(canDragFile)" @click="explorerCommand('delete')">删除 <small>Delete</small></button>
          </template>
          <template v-if="contextMenu.document">
            <hr>
            <button v-if="contextMenu.document.role === 'manager'" role="menuitem" @click="fileAction('share')">分享权限…</button>
            <button v-if="contextMenu.document.role === 'manager' && !contextMenu.document.collaborative" role="menuitem" @click="fileAction('collaborate')">启用多人协作</button>
            <button v-if="contextMenu.document.role === 'manager' && contextMenu.document.collaborative" role="menuitem" @click="fileAction('stop-collaboration')">结束协作并保存为普通文件</button>
            <button role="menuitem" @click="fileAction('copy')">另存为副本</button>
            <button role="menuitem" @click="fileAction('download')">下载文件</button>
          </template>
        </template>
      </div>
    </template>
    <div v-if="dialog" class="modal-backdrop" @keydown.esc="!busy && (dialog = '')">
      <form class="modal" role="dialog" aria-modal="true" :aria-label="dialogTitles[dialog]" @submit.prevent="submit">
        <h3>{{ dialogTitles[dialog] }}</h3>
        <template v-if="dialog === 'move' || dialog === 'explorer-move'"><label for="graph-folder">目标文件夹</label><select id="graph-folder" v-model="targetFolder"><option value="">根目录</option><option v-for="folder in folderRows" :key="folder.id" :value="folder.id" :disabled="dialog === 'explorer-move' && operationNodes.some(node => !canDropFile(node, { id: `folder:${folder.id}`, name: folder.title, kind: 'directory' }))">{{ folderPath(folder.id) }}</option></select></template>
        <p v-else-if="dialog === 'delete'">删除“{{ graphFileName(title) }}”？此操作无法撤销。</p>
        <p v-else-if="dialog === 'delete-folder'">删除当前空文件夹？</p>
        <p v-else-if="dialog === 'explorer-delete'">删除 {{ operationNodes.map(node => `“${node.name}”`).join('、') }}？文件夹内的全部内容将一并删除，此操作无法撤销。</p>
        <template v-else><label for="graph-name">名称</label><input id="graph-name" v-model="name" autofocus autocomplete="off" maxlength="120"></template>
        <p v-if="error" class="dialog-error">{{ error }}</p>
        <div class="dialog-actions"><button type="button" :disabled="busy" @click="dialog = ''">取消</button><button class="primary" :disabled="busy" type="submit">{{ busy ? '处理中…' : '确定' }}</button></div>
      </form>
    </div>
  </main>
</template>

<style scoped>
.gallery-drag-preview{position:fixed;z-index:10000;pointer-events:none;display:flex;flex-direction:column;gap:4px;max-width:220px;padding:9px 12px;border:1px solid #657286;border-radius:7px;background:#242b34;color:#dce5f1;box-shadow:0 4px 16px #0003;font-size:12px}
.gallery-drag-preview strong{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-weight:500}
.gallery-drag-preview small{color:#9aa9bc;font-size:10px}
.gallery-drag-preview.accepted{border-color:#76a9ff}.gallery-drag-preview.accepted small{color:#76a9ff}
.gallery-header-action{display:flex;align-items:center;justify-content:center;width:26px;height:26px;border:0;border-radius:4px;background:transparent;color:var(--reader-muted);cursor:pointer}
.gallery-header-action:hover,.gallery-header-action[aria-pressed="true"]{background:var(--reader-hover);color:var(--reader-text)}
.gallery-header-action:disabled{opacity:.4;cursor:default}
.details-times{display:flex;flex:0 1 auto;flex-wrap:wrap;gap:0 8px;height:18px;line-height:18px;min-width:0;overflow:hidden;white-space:nowrap;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}
.details-ref{padding:0;border:0;background:transparent;font-size:12px;font-weight:400;color:var(--reader-accent,#3269d9);text-decoration:none;cursor:pointer;font-variant-numeric:tabular-nums}
.details-ref:hover{text-decoration:underline}
.details-readonly{font-size:11px;color:var(--reader-muted);opacity:.8}
.details-mode{flex:none;padding:2px 8px;border-radius:4px;font-size:12px;line-height:18px;color:var(--reader-muted);background:transparent}
.details-mode[aria-pressed="true"]{color:var(--reader-text);border-color:var(--reader-accent,#3269d9)}
.gallery-header-action svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round}
.menu-items.library-context{position:fixed;right:auto;max-width:calc(100vw - 28px);max-height:calc(100dvh - 16px);overflow-y:auto}
.graph-workspace{height:100%;width:100%;min-height:0;min-width:0;overflow:hidden;display:flex;font-size:14px}.graph-files{padding:4px;flex:1;min-height:0}button,input,select{font:inherit;color:inherit}button{cursor:pointer;border:1px solid var(--reader-border);border-radius:6px;background:var(--reader-content);padding:7px 12px}button:hover{background:var(--reader-hover)}button:disabled{opacity:.5;cursor:default}a{color:inherit;text-decoration:none}.menu-dismiss{position:fixed;inset:0;z-index:20}.menu-items{position:absolute;top:36px;right:0;width:172px;padding:6px;background:var(--reader-content);border:1px solid var(--reader-border);border-radius:8px;box-shadow:0 10px 28px #17203320;z-index:21}.menu-items button{display:block;width:100%;border:0;text-align:left}.menu-items hr{border:0;border-top:1px solid #eef1f5;margin:5px}.danger{color:#be3737}.canvas{flex:1;min-height:0;position:relative;background:var(--reader-content)}.editor-slot{position:absolute;inset:0}.editor-slot.parked{visibility:hidden;pointer-events:none}.error{padding:10px 16px;background:#fff0ec;color:#a33725;font-size:12px}.error button{margin-left:10px;font-size:12px}.welcome{height:100%;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:14px}.welcome-icon{font-size:64px;color:#6898e8}.welcome h2{margin:0;font-size:22px}.welcome p{color:var(--reader-muted);margin:0 0 12px}.primary{background:#3269d9;color:white;border-color:#3269d9}.primary:hover{background:#285abf}.busy{position:absolute;inset:0;display:grid;place-items:center;background:var(--reader-content);z-index:10;pointer-events:auto}.modal-backdrop{position:fixed;inset:0;background:#0f172a55;display:grid;place-items:center;z-index:50}.modal{background:var(--reader-content);border-radius:12px;padding:24px;width:min(380px,85vw);box-shadow:0 20px 80px #0003}.modal h3{margin:0 0 22px;font-size:18px}.modal label{display:block;color:var(--reader-muted);font-size:12px;margin-bottom:8px}.modal input,.modal select{width:100%;box-sizing:border-box;background:var(--reader-content);border:1px solid var(--reader-border);padding:9px;border-radius:6px}.dialog-actions{display:flex;justify-content:flex-end;gap:10px;margin-top:24px}.dialog-error{color:#b43d2c;font-size:12px}


.error{max-height:30%;overflow:auto;overflow-wrap:anywhere}
.welcome{min-height:0;overflow:auto;text-align:center;padding:12px;box-sizing:border-box}
.graph-settings{flex:1;min-height:0;overflow:auto;background:var(--reader-content)}

.details-share{flex:0 0 26px}
.details-share svg{flex-shrink:0;min-width:16px}
</style>

<style scoped>
.graph-workspace{flex-direction:column}.graph-workspace > :deep(.dock-workspace){flex:1;min-height:0;width:100%}
.graph-files{display:flex;flex-direction:column}.graph-files :deep(.resource-tree){flex:1}
.agent-pane{display:flex;flex-direction:column;min-height:0;height:100%}.agent-pane>:last-child{flex:1;min-height:0}
.organization-action{display:flex;align-items:center;gap:8px;padding:6px 10px;font-size:12px;color:var(--reader-text)}.organization-action button{font:inherit;background:var(--reader-panel);color:inherit;border:1px solid var(--reader-border);border-radius:4px;padding:3px 8px;cursor:pointer;flex:none;white-space:nowrap}.organization-action button:disabled{opacity:.5;cursor:default}.organization-action span{min-width:0;overflow-wrap:anywhere}.organization-action .muted{color:var(--reader-muted)}
.menu-items small{float:right;color:var(--reader-muted);font-size:10px;line-height:20px}
</style>
