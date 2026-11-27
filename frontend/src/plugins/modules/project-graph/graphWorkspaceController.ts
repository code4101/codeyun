import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteLocation, RouteNavigation } from '@/router/reactRoute'
import { compatibilityHref, readBrowserQuery } from '@/router/resolveCompatibility'
import { resolveUiPresentation } from '@/router/uiPresentation'
import { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from '@/features/reader/readerThemeOptions'
import type { AgentTaskQueueHandle } from '@/features/agent-tasks/AgentTaskQueue'
import { createWorkspaceState } from '@/utils/workspaceState'
import type { GalleryControls } from './GalleryTool'
import type { GallerySnapshot, GalleryCommand, GalleryCanvasDrag, GalleryDrop } from './gallery'
import type { GraphCanvasHandle, GraphCanvasEventMap } from './graphCanvasController'
import type { createNodeDetailsController } from './nodeDetailsController'
import { graphBaseName, graphFileName } from './fileName'
import { createGraphLibrary, type GraphDocument, type GraphFolder, type GraphNodeDetails } from './storage'
import { referenceDetails, type NodeDocumentAction } from './documentRefs'
import { updateNoteDoc } from '@/api/noteDocuments'
import { writePlateContent } from '@/components/rich-text/plateDocument'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { dockWindowLayoutItems, executeDockWindowCommand, type WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import { graphResourceTree } from './resourceTree'
import { canManageResource, canMoveResource, resourceDestination } from './resourceOperations'

type NodeDetailsController = ReturnType<typeof createNodeDetailsController>
type NodeDetailsView = ReturnType<NodeDetailsController['getSnapshot']>

/** One graph library session owns open tabs, draft handoff and URL synchronization. */
export function createGraphWorkspaceController(account: AccountSession, navigation: RouteNavigation, initialRoute: ReactRouteLocation) {
  const generation = account.getGeneration()
  const lifetime = new AbortController()
  const stopAccount = account.subscribe(() => {
    if (account.getGeneration() !== generation) lifetime.abort()
  })
  const { cell: ref, computed, watch, afterUpdate, dispose: disposeState } = createWorkspaceState()
  const subscribers = new Set<() => void>()
  const route = ref(initialRoute)
  let forwarded = ''
  const library = createGraphLibrary(account, { signal: lifetime.signal })
  const editorKey = ref('')
  const graphStorage = library.storage
  const changeGraphLibrary = library.change
  const tabsKey = `codeyun.project-graph.tabs:${library.ownerId}`
  const themeKey = `codeyun.project-graph.theme:${library.ownerId}`
  const theme = ref<LibraryReaderTheme>('dark')
  try { const saved = localStorage.getItem(themeKey); if (LIBRARY_READER_THEME_OPTIONS.some(option => option.value === saved)) theme.value = saved as LibraryReaderTheme } catch { /* Default dark. */ }
  watch(theme, value => { try { localStorage.setItem(themeKey, value) } catch { /* Session preference. */ } })
  const dock = createWorkbenchDockState(`codeyun.project-graph.dock:${library.ownerId}`, [
    { id: 'files', title: '资源管理器', icon: 'library', position: 'left', open: true },
    { id: 'gallery', title: '图库', icon: 'library', position: 'right' },
    { id: 'details', title: '正文', icon: 'document', position: 'right' },
    { id: 'agent', title: 'AI 任务队列', icon: 'agent', position: 'right' },
    { id: 'todos', title: '待办', icon: 'todo', position: 'right' },
  ])
  const dockSnapshot = ref(dock.getSnapshot())
  const stopDock = dock.subscribe(() => { dockSnapshot.value = dock.getSnapshot() })
  const visibleTools = ref(new Set<string>())
  function toolVisibility(id: string, visible: boolean) {
    if (visibleTools.value.has(id) === visible) return
    const next = new Set(visibleTools.value)
    if (visible) next.add(id)
    else next.delete(id)
    visibleTools.value = next
  }
  const opened = ref<string[]>([])
  // The user closed every tab: reopen empty rather than falling back to the first file.
  const closedAll = (() => { try { return localStorage.getItem(tabsKey) === '[]' } catch { return false } })()
  try { const saved = JSON.parse(localStorage.getItem(tabsKey) || '[]'); if (Array.isArray(saved)) opened.value = saved.filter((id): id is string => typeof id === 'string') } catch { /* Empty workspace. */ }
  watch(opened, ids => { try { localStorage.setItem(tabsKey, JSON.stringify(ids)) } catch { /* Session remains usable. */ } })
  const expanded = ref(new Set<string>())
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
    const windowItems = [...dockWindowLayoutItems(dockSnapshot.value.layout), { id: 'open-standalone', label: '单独打开本页' }]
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
      const target = compatibilityHref({ ...route.value, query: { ...route.value.query, ui: '1' } })
      window.open(navigation.resolve(target), '_blank', 'noopener,noreferrer')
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
  const editors = ref(new Map<string, GraphCanvasHandle>())
  const canvasRemoval = new Map<string, () => void>()
  let slotSequence = 0
  function bindEditor(key: string, handle: GraphCanvasHandle | null) {
    const next = new Map(editors.value)
    if (handle) next.set(key, handle)
    else next.delete(key)
    editors.value = next
    if (!handle) {
      canvasRemoval.get(key)?.()
      canvasRemoval.delete(key)
    }
  }
  /** Events of a hidden editor never reach the workspace's single active state. */
  const live = (key: string) => mounted.value && key === editorKey.value
  function dropSlot(id: string) { slots.value = slots.value.filter(slot => slot.id !== id) }
  /** Switching saves the outgoing graph in the background: the new one shows at once while the
   * kept-alive editor finishes its save, pinned (never evicted or pruned) until it succeeds. A failure
   * is reported with a way back to that graph, where the unsaved draft still is: the rule that a failed
   * save keeps the user's work holds without every switch waiting on it. */
  const leaving = new Map<string, Promise<void>>()
  const leaveFailure = ref<{ key: string; id: string; title: string; message: string } | null>(null)
  function saveInBackground(slot: EditorSlot, target: GraphCanvasHandle) {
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
    const keep = (slot: EditorSlot) => !!editors.value.get(slot.key)?.isPresented() && !documents.value.find(doc => doc.id === slot.id)?.collaborative
    if (previous && (previous.id === id || !keep(previous) || loadFailed.value)) slots.value = slots.value.filter(slot => slot !== previous)
    if (fresh) dropSlot(id)
    let slot = slots.value.find(item => item.id === id)
    if (slot && !keep(slot)) { slots.value = slots.value.filter(item => item !== slot); slot = undefined }
    if (!slot && id) { slot = { id, key: `${id}:${++slotSequence}`, title: fileTitle, used: 0 }; slots.value = [...slots.value, slot] }
    if (slot) { slot.used = ++slotSequence; slot.title = fileTitle; slots.value = [...slots.value] }
    const stale = slots.value.filter(item => item !== slot && !leaving.has(item.key)).sort((a, b) => b.used - a.used).slice(KEEP_ALIVE - 1)
    if (stale.length) slots.value = slots.value.filter(item => !stale.includes(item))
    editorKey.value = slot?.key ?? ''
  }
  const editor = computed(() => editors.value.get(editorKey.value))
  const activeEditor = computed(() => editor.value)
  const activeGallery = ref<GallerySnapshot | null>(null)
  const galleryTool = ref<GalleryControls | null>(null)
  let latestGallery: GalleryControls | null = null
  function bindGallery(controls: GalleryControls | null) {
    latestGallery = controls
    const previous = galleryTool.value
    if (!controls) { galleryTool.value = null; return }
    if (previous?.scope === controls.scope && previous.locked === controls.locked &&
      previous.searchOpen === controls.searchOpen && previous.creating === controls.creating) return
    galleryTool.value = {
      ...controls,
      canvasDrag: value => latestGallery?.canvasDrag(value),
      toggleSearch: () => latestGallery?.toggleSearch(),
      toggleCreate: () => latestGallery?.toggleCreate(),
    }
  }
  const canvasGalleryDrag = ref<(GalleryCanvasDrag & { destination?: string }) | null>(null)
  function galleryDrag(value: GalleryCanvasDrag) {
    if (busy.value || auxiliary.value.active) { galleryTool.value?.canvasDrag({ ...value, phase: 'cancel' }); canvasGalleryDrag.value = null; return }
    if (value.phase === 'move' && !visibleTools.value.has('gallery')) dock.open('gallery')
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
  const detailsTool = ref<NodeDetailsController | null>(null)
  const detailsView = ref<NodeDetailsView | null>(null)
  let stopDetails: (() => void) | undefined
  function bindDetails(controller: NodeDetailsController | null) {
    stopDetails?.()
    detailsTool.value = controller
    detailsView.value = controller?.getSnapshot() ?? null
    stopDetails = controller?.subscribe(() => { detailsView.value = controller.getSnapshot() })
  }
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
    const graphId = documentId.value
    const target = editor.value
    const collaborative = current.value?.collaborative
    if (!graphId || referenceBusy.value) return
    referenceBusy.value = true; error.value = ''
    try {
      await flush()
      const result = await library.nodeDocument(graphId, nodeId, action, docId)
      if (collaborative || graphId !== documentId.value || target !== editor.value) return
      target?.setReference(nodeId, result.documentId && action !== 'detach' ? referenceDetails(result.documentId) : [])
      await target?.flush()
    } catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
    finally { referenceBusy.value = false }
  }
  /** Share the selected node's document: its own access dialog, plus the graphs that reference it. */
  const shareOpen = ref(false)
  const shareTarget = ref<{ documentId: string; graphs: { id: string; title: string }[] }>({ documentId: '', graphs: [] })
  let shareRequest = 0
  const closeDocumentShare = () => { shareOpen.value = false; shareRequest++ }
  const notice = ref('')
  let noticeTimer: ReturnType<typeof setTimeout> | undefined
  function notifyShareSaved() {
    clearTimeout(noticeTimer)
    notice.value = '权限设置已保存'
    noticeTimer = setTimeout(() => { notice.value = '' }, 3000)
  }
  async function openShare(documentId: string) {
    const request = ++shareRequest
    shareTarget.value = { documentId, graphs: [] }
    shareOpen.value = true
    try { const result = await library.documentGraphs(documentId); if (request === shareRequest) shareTarget.value = { documentId, graphs: result.graphs } }
    catch { /* The dialog still manages access; the reference list is informational. */ }
  }
  /** The first keystroke starts idempotent allocation while the local draft stays editable. */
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
      async save(id: string, value: unknown[]) {
        lifetime.signal.throwIfAborted()
        await updateNoteDoc(id, { content: writePlateContent(value) }, lifetime.signal)
      },
    }
  })
  /** A save advances only its own row; the file tree is never re-fetched for it. */
  function markSaved(id: string, saved?: { revision: number; updatedAt?: number }) {
    const row = documents.value.find(doc => doc.id === id)
    if (row && saved) documents.value = documents.value.map(doc => doc === row
      ? { ...row, revision: saved.revision, updatedAt: saved.updatedAt || row.updatedAt } : doc)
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
  const documentId = computed(() => typeof route.value.query.doc === 'string' ? route.value.query.doc : '')
  const title = ref(''), documents = ref<GraphDocument[]>([]), folders = ref<GraphFolder[]>([])
  const loadFailed = ref(false), folderId = ref(''), error = ref(''), busy = ref(false), mounted = ref(false)
  const input = ref<HTMLInputElement | null>(null)
  const dialog = ref(''), name = ref(''), targetFolder = ref('')
  const explorerSelection = ref<ResourceNode[]>([]), operationNodes = ref<ResourceNode[]>([])
  const clipboard = ref<{ action: 'move' | 'copy'; nodes: ResourceNode[] } | null>(null)
  const cutIds = computed(() => clipboard.value?.action === 'move' ? clipboard.value.nodes.map(node => node.id) : [])
  const contextMenu = ref<{ x: number; y: number; folder: boolean; document?: GraphDocument; tab?: boolean } | null>(null)
  function closeContext() { contextMenu.value = null }
  function showContext(event: MouseEvent, id?: string, doc?: GraphDocument, tab = false) {
    if (busy.value) return
    if (!tab) folderId.value = id ?? doc?.folderId ?? ''
    contextMenu.value = { x: event.clientX, y: event.clientY, folder: id !== undefined && !!id, document: doc, tab }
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
  const current = computed(() => documents.value.find(item => item.id === documentId.value))
  const agentQueue = ref<AgentTaskQueueHandle | null>(null)
  const organizationMessage = ref('')
  async function organizeDocument() {
    const tool = detailsTool.value
    if (!tool || !detailsView.value?.canOrganize || detailsView.value.organizing) return
    organizationMessage.value = ''
    try {
      const result = await tool.organize()
      organizationMessage.value = result.changed ? `已整理 ${result.organized} 条${result.skipped ? `，跳过 ${result.skipped} 条` : ''}` : '文档已整齐，无需修改'
    } catch (reason) { organizationMessage.value = reason instanceof Error ? reason.message : String(reason) }
  }
  const shareDocument = ref<GraphDocument | undefined>(undefined)
  const closeGraphShare = () => { shareDocument.value = undefined }
  const currentTabId = documentId
  function ensureDocumentTab(id: string) { if (id && !opened.value.includes(id)) opened.value = [...opened.value, id] }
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
  })
  function openSettings() { settingsActive.value = true }
  const tabs = computed(() => [
    ...fileTabs.value,
    ...auxiliary.value.tabs.map(tab => ({ ...tab, id: `aux:${tab.id}` })),
    ...(settingsActive.value ? [{ id: 'view:settings', title: '设置' }] : []),
  ])
  const tree = computed(() => graphResourceTree(folders.value, documents.value, expanded.value))
  function toggleFolders(nodes: ResourceNode[], expand: boolean) {
    const next = new Set(expanded.value)
    for (const node of nodes) { if (expand) next.add(node.id); else next.delete(node.id) }
    expanded.value = next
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
      const nextExpanded = new Set(expanded.value)
      let parent = destination
      while (parent && !nextExpanded.has('folder:' + parent)) {
        nextExpanded.add(`folder:${parent}`)
        parent = folders.value.find(folder => folder.id === parent)?.parentId ?? ''
      }
      expanded.value = nextExpanded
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
      while (busy.value && !lifetime.signal.aborted) await new Promise<void>(resolve => {
        function finish() { stop(); lifetime.signal.removeEventListener('abort', finish); resolve() }
        const stop = watch(busy, value => { if (!value) finish() })
        lifetime.signal.addEventListener('abort', finish, { once: true })
      })
      if (lifetime.signal.aborted) return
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
    if (busy.value || lifetime.signal.aborted) return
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
    if (id !== documentId.value) {
      const from = route.value
      const query = { ...from.query }
      if (id) query.doc = id
      else delete query.doc
      const to = { ...from, query, fullPath: compatibilityHref({ ...from, query }) }
      route.value = to
      forwarded = to.fullPath
      if (navigation.replaceCurrent) navigation.replaceCurrent(from.fullPath, to.fullPath)
      else navigation.replace(to.fullPath)
    }
    if (id) ensureDocumentTab(id)
    title.value = fileTitle; mounted.value = !!id
    await afterUpdate()
  }
  // Closed tabs and deleted or collaborative files leave no hidden editor behind.
  watch([opened, documents], () => {
    const kept = slots.value.filter(slot => slot.key === editorKey.value || leaving.has(slot.key)
      || (opened.value.includes(slot.id) && documents.value.some(doc => doc.id === slot.id && !doc.collaborative)))
    if (kept.length !== slots.value.length) slots.value = kept
  })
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
        const slot = slots.value.find(item => item.id === doc.id)
        const removed = slot && editors.value.has(slot.key)
          ? new Promise<void>(resolve => canvasRemoval.set(slot.key, resolve)) : undefined
        dropSlot(doc.id); mounted.value = false; await afterUpdate()
        await removed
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
  async function importDocument(file: File | undefined) {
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
  let pendingFocus = typeof route.value.query.node === 'string' ? route.value.query.node : ''
  watch(() => route.value.query.node, value => {
    pendingFocus = typeof value === 'string' ? value : ''
    if (pendingFocus) editor.value?.focusNode(pendingFocus)
  })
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
      if (lifetime.signal.aborted) return
      editorWarm.value = true
      detailsTool.value?.warm()
      void import('@/features/notes/components/NoteDocumentEditor').catch(() => {})
    }
    'requestIdleCallback' in window ? window.requestIdleCallback(warm, { timeout: 5000 }) : setTimeout(warm, 2000)
  }
  let warmTimer: ReturnType<typeof setTimeout> | undefined
  function start() {
    warmTimer = setTimeout(warmDocumentEditor, 15000)
    // Serve the page/iframe HTML shells from cache on the next visit.
    if (import.meta.env?.PROD && 'serviceWorker' in navigator) navigator.serviceWorker.register('/pgraph-sw.js').catch(() => undefined)
    return run(async () => {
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
        const nextExpanded = new Set(expanded.value)
        while (parent && !nextExpanded.has('folder:' + parent)) {
          nextExpanded.add('folder:' + parent)
          parent = folders.value.find(folder => folder.id === parent)?.parentId ?? ''
        }
        expanded.value = nextExpanded
        const started = slots.value.find(slot => slot.key === editorKey.value)
        if (started && started.id === doc.id && !doc.collaborative) { title.value = doc.title; slots.value = slots.value.map(slot => slot === started ? { ...slot, title: doc.title } : slot); ensureDocumentTab(doc.id) }
        else await mountDocument(doc.id, doc.title, '', true)
      } else if (early) await mountDocument('', '')
      if (!explicitDocument && restoredSelection.active === 'view:settings') openSettings()
    })
  }
  async function prepareNavigation(path: string) {
    if (path === forwarded) return true
    const target = new URL(path, location.href)
    if (target.pathname === route.value.path && readBrowserQuery(target.search).doc === route.value.query.doc) return true
    try { await flushForLeave(); await settleLeaving(); return true }
    catch (reason) { if (!lifetime.signal.aborted) error.value = String(reason); return false }
  }

  async function setLocation(next: ReactRouteLocation) {
    if (lifetime.signal.aborted || next.fullPath === route.value.fullPath) return
    forwarded = ''
    route.value = next
    pendingFocus = typeof next.query.node === 'string' ? next.query.node : ''
    const id = documentId.value
    if ((slots.value.find(slot => slot.key === editorKey.value)?.id ?? '') === id) return
    const target = documents.value.find(doc => doc.id === id)
    await mountDocument(id, target?.title ?? '')
  }


  function canvasEvents(key: string, id: string): GraphCanvasEventMap {
    const whenActive = <Args extends unknown[]>(action: (...args: Args) => void) => (...args: Args) => {
      if (live(key) && !lifetime.signal.aborted) action(...args)
    }
    return {
      gallery: whenActive(receiveGallery),
      galleryDrag: whenActive(galleryDrag),
      galleryDrop: whenActive(galleryDrop),
      auxiliary: whenActive(value => { auxiliary.value = value }),
      menu: whenActive(receiveMenu),
      command: whenActive(menuCommand),
      details: whenActive(value => { details.value = value }),
      status: whenActive(onStatus),
      error: whenActive(value => { error.value = value }),
      errorCleared: whenActive(value => { if (error.value === value) error.value = '' }),
      loadFailed: whenActive(() => { loadFailed.value = true }),
      saved(value) {
        if (lifetime.signal.aborted) return
        markSaved(id, value)
        slotSaved(key)
      },
    }
  }

  const getSnapshot = computed(() => ({
    showWorkbench: resolveUiPresentation(route.value.query, { supportsContentOnly: true }).showWorkbench,
    theme: theme.value, dock: dockSnapshot.value, busy: busy.value, tabs: tabs.value, tree: tree.value, cutIds: cutIds.value,
    documentId: documentId.value, current: current.value, title: title.value, mounted: mounted.value,
    loadFailed: loadFailed.value, editorKey: editorKey.value, slots: slots.value, visibleTools: visibleTools.value,
    auxiliary: auxiliary.value, settingsActive: settingsActive.value, leaveFailure: leaveFailure.value, error: error.value,
    activeGallery: activeGallery.value, galleryScope: galleryScope.value, canvasGalleryDrag: canvasGalleryDrag.value,
    galleryTool: galleryTool.value, details: details.value, detailsTarget: detailsTarget.value,
    detailsTool: detailsTool.value, detailsView: detailsView.value, editorWarm: editorWarm.value,
    referenceBusy: referenceBusy.value, pendingHost: pendingHost.value, agentQueue: agentQueue.value,
    organizationMessage: organizationMessage.value, contextMenu: contextMenu.value, menuReady: menuReady.value,
    clipboard: clipboard.value, explorerSelection: explorerSelection.value, dialog: dialog.value, name: name.value,
    targetFolder: targetFolder.value, folderRows: folderRows.value, operationNodes: operationNodes.value, notice: notice.value,
    workspaceMenus: workspaceMenus.value, sharing: shareDocument.value && {
      documentId: shareDocument.value.id, title: shareDocument.value.title, library, onClose: closeGraphShare,
    },
    documentSharing: shareOpen.value ? {
      noteRef: shareTarget.value.documentId, graphs: shareTarget.value.graphs,
      onClose: closeDocumentShare, onSaved: notifyShareSaved,
    } : undefined,
  }))
  watch(getSnapshot, () => { for (const listener of subscribers) listener() })

  return {
    start, prepareNavigation, setLocation, dock, graphStorage, agentView: library.agentView,
    getSnapshot: () => getSnapshot.value,
    subscribe(listener: () => void) {
      subscribers.add(listener)
      return () => { subscribers.delete(listener) }
    },
    dispose() {
      lifetime.abort()
      stopAccount()
      stopDock()
      stopDetails?.()
      clearTimeout(warmTimer)
      clearTimeout(noticeTimer)
      for (const resolve of canvasRemoval.values()) resolve()
      canvasRemoval.clear()
      subscribers.clear()
      disposeState()
    },
    bindEditor, canvasEvents, bindDetails, toolVisibility, viewStateKey, selectMenu,
    refreshMenu: () => activeEditor.value?.refreshMenu(),
    setTheme: (value: LibraryReaderTheme) => { theme.value = value },
    bindGallery,
    bindAgentQueue: (value: AgentTaskQueueHandle | null) => { agentQueue.value = value },
    bindInput: (element: HTMLInputElement | null) => { input.value = element },
    editDetails, nodeDocument, openShare, organizeDocument, galleryAction,
    previewGalleryItem: (value: Parameters<GraphCanvasHandle['previewGalleryItem']>[0]) => activeEditor.value?.previewGalleryItem(value),
    locateNode: (id: string) => editor.value?.focusNode(id),
    todoHref: (nodeId: string) => navigation.resolve(compatibilityHref({
      path: '/notes/project-graph', query: { doc: documentId.value, node: nodeId }, hash: '',
    })),
    openNode, toggleFolders, canDropFile, canDragFile, selectResources, treeContext, explorerCommand, moveFile,
    activateTab, closeTab, moveTab, tabContext, ask, closeContext, showContext, resetView, fileAction, folderPath,
    openFilePicker: () => { closeContext(); input.value?.click() }, importDocument,
    setName: (value: string) => { name.value = value },
    setTargetFolder: (value: string) => { targetFolder.value = value },
    closeDialog: () => { if (!busy.value) dialog.value = '' },
    submit,
    leaveFailureReturn: () => {
      const doc = documents.value.find(item => item.id === leaveFailure.value?.id)
      if (doc) void open(doc)
    },
    reopen: () => run(() => mountDocument(documentId.value, title.value)),
    retrySave: () => run(flush),
    exportDraft: () => activeEditor.value?.exportDocument(),
    download: () => run(() => downloadPortable(documentId.value, title.value)),
  }
}

export type GraphWorkspaceController = ReturnType<typeof createGraphWorkspaceController>
