import {
  fetchDeviceDirectoryItems,
  fetchDeviceEntryDeleteTask,
  fetchDeviceEntryDeleteTasks,
  startDeviceEntryDelete,
  type DeviceDirectoryListing,
  type DeviceFileSelector,
} from '@/api/deviceFiles'
import { fetchDevices } from '@/api/deviceEntries'
import type { WeChatStorageRoot } from '@/api/wechatArchive'
import { markBootPerf } from '@/utils/bootPerf'
import { monitorPolledTask } from '@/utils/longTask'
import {
  DEVICE_ROOT_SENTINEL, DIRECTORY_SORT_PROGRAM, NODE_PAGE_SIZE, SIZE_BAR_COLOR_MODE_STORAGE_KEY,
  SIZE_BAR_MODE_STORAGE_KEY, SIZE_VALUE_MODE_STORAGE_KEY, STORAGE_VIEW_STORAGE_KEY, SYSTEM_ROOT_KEY,
  WECHAT_WORKSPACE_STATE_STORAGE_KEY, WORKSPACE_STATE_STORAGE_KEY, appendVisibleGroup,
  buildDiskRootOptions, canDeleteNode, collectWorkspaceTreeState, createNodes, getNodeStateKey,
  getPathRelativeToRoot, getRequestStateKey, isActiveDeleteStatus, isPathWithinScope, joinRootPath,
  normalizeSizeBarColorMode, normalizeSizeBarMode, normalizeSizeValueMode, normalizeStorageView,
  normalizeVisibleLimit, normalizeWechatDirectoryListing, readWorkspaceState, toActiveDeleteTask,
  type ActiveDeleteTask, type RootOption, type SizeBarColorMode, type SizeBarMode, type SizeValueMode,
  type StorageMoreRow, type StorageNode, type StorageView, type StorageVisibleRow, type StorageWorkspaceState,
} from './storageModel'

export type StorageSource = 'cluster' | 'wechat'
type DeviceOption = { id: string; device_id: string; name: string }
type LoadOptions = { saved?: StorageWorkspaceState | null; prefetched?: DeviceDirectoryListing | null }
type Notice = { kind: 'error' | 'status'; message: string }

const systemRoot: RootOption = {
  key: SYSTEM_ROOT_KEY, label: '设备根目录', path: '列出磁盘或系统根',
  rootKey: null, absolutePath: null, system: true,
}

function readPreference(key: string): string | null {
  try { return window.localStorage.getItem(key) } catch { return null }
}

function writePreference(key: string, value: string) {
  try { window.localStorage.setItem(key, value) } catch { /* Browsing works without local storage. */ }
}

function errorMessage(error: unknown, fallback: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' ? detail : error instanceof Error && error.message ? error.message : fallback
}

function usePrefetched(request: DeviceFileSelector, listing?: DeviceDirectoryListing | null) {
  if (!listing) return false
  return request.absolute_path
    ? listing.absolute_path === request.absolute_path
    : listing.root === request.root && listing.current_path === (request.path || '')
}

export class StorageController {
  readonly isWechat: boolean
  private readonly storageKey: string
  private readonly listeners = new Set<() => void>()
  private version = 0
  private activation = 0
  private deviceVersion = 0
  private rootVersion = 0
  private nodeSequence = 0
  private deleteVersion = 0
  private ready = false
  private persistTimer: number | undefined
  private restoring: StorageWorkspaceState | null = null
  private deferredRestore = false
  private scroll = { top: 0, left: 0 }
  private listing: DeviceDirectoryListing | null = null
  private rootLimit = NODE_PAGE_SIZE

  devices: DeviceOption[] = []
  roots: RootOption[]
  entryId = ''
  rootKey = SYSTEM_ROOT_KEY
  path = ''
  nodes: StorageNode[] = []
  request: DeviceFileSelector | null = null
  activeView: StorageView
  sizeValueMode = normalizeSizeValueMode(readPreference(SIZE_VALUE_MODE_STORAGE_KEY)) ?? 'total'
  sizeBarMode = normalizeSizeBarMode(readPreference(SIZE_BAR_MODE_STORAGE_KEY)) ?? 'siblingMax'
  sizeBarColorMode = normalizeSizeBarColorMode(readPreference(SIZE_BAR_COLOR_MODE_STORAGE_KEY)) ?? 'depth'
  loadingDevices = true
  loadingRoots = false
  loading = false
  refreshing = false
  loadError = ''
  deviceError = ''
  notice: Notice | null = null
  deleteSubmittingNodeId = ''
  activeDeleteTask: ActiveDeleteTask | null = null
  scrollRequest = this.scroll

  constructor(source: StorageSource) {
    this.isWechat = source === 'wechat'
    this.storageKey = this.isWechat ? WECHAT_WORKSPACE_STATE_STORAGE_KEY : WORKSPACE_STATE_STORAGE_KEY
    this.roots = this.isWechat ? [] : [systemRoot]
    this.activeView = this.isWechat ? 'tree' : normalizeStorageView(readPreference(STORAGE_VIEW_STORAGE_KEY)) ?? 'tree'
  }

  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => { this.listeners.delete(listener) }
  }

  getSnapshot = () => this.version

  private publish() {
    this.version += 1
    this.listeners.forEach(listener => listener())
  }

  get selectedRoot() { return this.roots.find(root => root.key === this.rootKey) ?? this.roots[0] }
  get canBrowse() { return Boolean(this.entryId && this.selectedRoot) }
  get currentDisplayPath() {
    const path = this.listing?.absolute_path || this.request?.absolute_path
    return path === DEVICE_ROOT_SENTINEL ? '设备根目录' : path || this.request?.path || (this.request ? '根目录' : '未加载')
  }

  get duplicateRequest() { return this.canBrowse ? this.request ?? this.buildInputRequest() : null }

  visibleRows() {
    const rows: StorageVisibleRow[] = []
    appendVisibleGroup(rows, this.nodes, null, this.rootLimit, this.sizeValueMode)
    return rows
  }

  async initialize(signal: AbortSignal) {
    const activation = ++this.activation
    const saved = readWorkspaceState(this.storageKey)
    this.loadingDevices = true
    this.deviceError = ''
    this.publish()
    try {
      let preferredId: string | undefined
      if (this.isWechat) {
        const { fetchWechatStorageRoots } = await import('@/api/wechatArchive')
        if (signal.aborted) return
        const { items } = await fetchWechatStorageRoots()
        if (signal.aborted) return
        this.setWechatRoots(items)
        preferredId = items.find(item => item.current)?.device_id
      } else {
        const devices = await fetchDevices(signal)
        if (signal.aborted) return
        this.devices = devices
        preferredId = devices.find(device => device.mode === 'local')?.id
      }
      const savedId = this.devices.find(device => device.id === saved?.selectedEntryId)?.id
      const entryId = savedId ?? preferredId ?? this.devices[0]?.id
      if (entryId) await this.loadDevice(entryId, savedId ? saved : null)
    } catch (error) {
      if (signal.aborted) return
      this.deviceError = errorMessage(error, this.isWechat ? '加载微信目录失败' : '加载设备失败')
    } finally {
      if (activation === this.activation && !signal.aborted) {
        this.ready = true
        this.loadingDevices = false
        this.persistWorkspace()
        this.publish()
      }
    }
  }

  dispose() {
    this.persistWorkspace()
    this.ready = false
    this.activation += 1
    this.deviceVersion += 1
    this.rootVersion += 1
    this.deleteVersion += 1
    window.clearTimeout(this.persistTimer)
    this.persistTimer = undefined
  }

  private setWechatRoots(roots: WeChatStorageRoot[]) {
    this.devices = roots.map(root => ({
      id: root.device_id, device_id: root.device_id, name: root.label + (root.current ? '（当前）' : ''),
    }))
    this.roots = roots.map(root => ({
      key: root.device_id, label: root.label || root.device_id, path: root.device_root,
      rootKey: root.device_id, absolutePath: root.device_root, system: false,
    }))
  }

  async loadDevice(entryId: string, saved?: StorageWorkspaceState | null) {
    const version = ++this.deviceVersion
    this.deleteVersion += 1
    this.entryId = entryId
    this.activeDeleteTask = null
    this.deleteSubmittingNodeId = ''
    this.notice = null
    this.resetDirectory()
    this.rootKey = this.isWechat ? entryId : SYSTEM_ROOT_KEY
    if (!this.isWechat) this.roots = [systemRoot]
    this.loadingRoots = !this.isWechat
    this.publish()

    let prefetched: DeviceDirectoryListing | null = null
    if (!this.isWechat) {
      try {
        prefetched = await fetchDeviceDirectoryItems(entryId, {
          absolute_path: DEVICE_ROOT_SENTINEL, sort_program: DIRECTORY_SORT_PROGRAM,
        })
        if (version !== this.deviceVersion) return
        this.roots = [systemRoot, ...buildDiskRootOptions(prefetched)]
      } catch (error) {
        if (version !== this.deviceVersion) return
        this.notice = { kind: 'error', message: errorMessage(error, '加载磁盘根目录失败') }
      }
      this.loadingRoots = false
      if (saved && this.roots.some(root => root.key === saved.selectedRootKey)) this.rootKey = saved.selectedRootKey
      this.publish()
    }

    const request = saved?.currentRequest
    if (request && this.requestMatchesScope(request)) {
      const result = await this.loadRoot(request, { saved, prefetched })
      if (result || version !== this.deviceVersion) {
        if (version === this.deviceVersion && !this.isWechat) void this.syncDeleteTask(entryId)
        return
      }
    }
    if (version === this.deviceVersion && this.canBrowse) await this.loadRoot(this.buildInputRequest(), { prefetched })
    if (version === this.deviceVersion && !this.isWechat) void this.syncDeleteTask(entryId)
  }

  private requestMatchesScope(request: DeviceFileSelector) {
    if (this.isWechat) {
      return request.absolute_path
        ? isPathWithinScope(request.absolute_path, this.selectedRoot?.absolutePath || '')
        : request.root === this.entryId
    }
    return Boolean(request.absolute_path || (request.root && this.roots.some(root => root.rootKey === request.root)))
  }

  private resetDirectory() {
    this.rootVersion += 1
    this.path = ''
    this.nodes = []
    this.listing = null
    this.request = null
    this.loading = false
    this.refreshing = false
    this.loadError = ''
    this.restoring = null
    this.deferredRestore = false
    this.rootLimit = NODE_PAGE_SIZE
    this.restoreScroll()
  }

  changeRoot(rootKey: string) {
    this.resetDirectory()
    this.rootKey = rootKey
    if (this.isWechat) {
      this.entryId = rootKey
      this.deviceVersion += 1
    }
    this.persistWorkspace()
    this.publish()
  }

  changePath(path: string) {
    this.path = path
    this.publish()
  }

  private buildInputRequest(): DeviceFileSelector {
    const root = this.selectedRoot
    const path = this.path.trim()
    if (!root || root.system) return { absolute_path: path || DEVICE_ROOT_SENTINEL }
    if (root.absolutePath) return { absolute_path: joinRootPath(root.absolutePath, path) }
    return { root: root.rootKey ?? undefined, path }
  }

  private async fetchListing(request: DeviceFileSelector, entryId: string): Promise<DeviceDirectoryListing> {
    if (this.isWechat) {
      const { fetchWechatStorageDirectory } = await import('@/api/wechatArchive')
      const listing = await fetchWechatStorageDirectory({
        device_id: entryId, ...(request.absolute_path ? { absolute_path: request.absolute_path } : {}),
      })
      return normalizeWechatDirectoryListing(listing)
    }
    return fetchDeviceDirectoryItems(entryId, { ...request, sort_program: DIRECTORY_SORT_PROGRAM, recursive_stats_source: 'auto' })
  }

  private nextNodeId = () => String(++this.nodeSequence)

  private async loadRoot(request: DeviceFileSelector, { saved, prefetched }: LoadOptions = {}) {
    const version = ++this.rootVersion
    this.loading = true
    this.loadError = ''
    this.restoring = null
    this.deferredRestore = false
    this.publish()
    try {
      const listing = prefetched && usePrefetched(request, prefetched)
        ? prefetched : await this.fetchListing(request, this.entryId)
      if (version !== this.rootVersion) return false
      this.listing = listing
      this.request = request
      this.nodes = createNodes(listing, 0, this.nextNodeId, saved)
      this.rootLimit = normalizeVisibleLimit(saved?.rootVisibleLimit)
      const absolute = request.absolute_path
      this.path = absolute === DEVICE_ROOT_SENTINEL ? '' : absolute
        ? (getPathRelativeToRoot(this.selectedRoot?.absolutePath || '', absolute) ?? absolute)
        : request.path || ''
      this.restoreScroll()
      this.restoring = saved ?? null
      const canRestoreNow = this.activeView === 'tree' || absolute !== DEVICE_ROOT_SENTINEL
      if (saved && canRestoreNow) void this.restoreExpanded(version, saved)
      else if (saved) {
        this.deferredRestore = true
        if (saved.expandedKeys.length) markBootPerf('storage.restoreExpanded.deferred', {
          activeView: this.activeView, expandedCount: saved.expandedKeys.length,
        })
      }
      this.persistWorkspace()
      return true
    } catch (error) {
      if (version !== this.rootVersion) return false
      this.nodes = []
      this.listing = null
      this.loadError = errorMessage(error, '加载目录失败')
      return false
    } finally {
      if (version === this.rootVersion) {
        this.loading = false
        this.refreshing = false
        this.publish()
      }
    }
  }

  openDirectory() {
    if (this.canBrowse && !this.loadingRoots) void this.loadRoot(this.buildInputRequest())
  }

  reload() {
    if (!this.request) return this.openDirectory()
    this.refreshing = true
    return this.loadRoot(this.request, { saved: this.buildWorkspaceState() })
  }

  private async loadChildren(node: StorageNode, version: number, saved?: StorageWorkspaceState) {
    node.loading = true
    node.loadError = ''
    this.publish()
    try {
      const listing = await this.fetchListing(node.request, this.entryId)
      if (version !== this.rootVersion) return
      node.children = createNodes(listing, node.depth + 1, this.nextNodeId, saved)
      node.childrenLoaded = true
      node.expanded = true
      if (!saved) this.persistWorkspace()
    } catch (error) {
      if (version === this.rootVersion && !saved) node.loadError = errorMessage(error, '加载子目录失败')
    } finally {
      node.loading = false
      if (version === this.rootVersion) this.publish()
    }
  }

  private async restoreExpanded(version: number, saved: StorageWorkspaceState) {
    const keys = new Set(saved.expandedKeys)
    async function restore(controller: StorageController, nodes: StorageNode[]) {
      for (const node of nodes) {
        if (version !== controller.rootVersion) return
        if (node.isDir && keys.has(getNodeStateKey(node))) {
          await controller.loadChildren(node, version, saved)
          await restore(controller, node.children)
        }
      }
    }
    await restore(this, this.nodes)
    if (version !== this.rootVersion) return
    this.restoring = null
    this.restoreScroll(saved)
    this.persistWorkspace()
    this.publish()
  }

  setView(view: StorageView) {
    if (this.isWechat || this.activeView === view) return
    this.activeView = view
    writePreference(STORAGE_VIEW_STORAGE_KEY, view)
    if (view === 'tree') {
      if (this.restoring && this.deferredRestore) {
        this.deferredRestore = false
        if (this.restoring.expandedKeys.length) {
          markBootPerf('storage.restoreExpanded.replay', { expandedCount: this.restoring.expandedKeys.length })
        }
        void this.restoreExpanded(this.rootVersion, this.restoring)
      } else {
        this.scrollRequest = { ...this.scroll }
      }
    }
    this.publish()
  }

  toggleNode(node: StorageNode) {
    if (!node.isDir || node.loading || this.loading) return
    if (!node.childrenLoaded) {
      void this.loadChildren(node, this.rootVersion)
      return
    }
    node.expanded = !node.expanded
    this.persistWorkspace()
    this.publish()
  }

  revealMore(row: StorageMoreRow) {
    if (row.parent) row.parent.visibleChildLimit = Math.min(row.totalCount, row.parent.visibleChildLimit + NODE_PAGE_SIZE)
    else this.rootLimit = Math.min(row.totalCount, this.rootLimit + NODE_PAGE_SIZE)
    this.persistWorkspace()
    this.publish()
  }

  setSizeValueMode(mode: SizeValueMode) {
    this.sizeValueMode = mode
    writePreference(SIZE_VALUE_MODE_STORAGE_KEY, mode)
    this.publish()
  }

  setSizeBarMode(mode: SizeBarMode) {
    this.sizeBarMode = mode
    writePreference(SIZE_BAR_MODE_STORAGE_KEY, mode)
    this.publish()
  }

  setSizeBarColorMode(mode: SizeBarColorMode) {
    this.sizeBarColorMode = mode
    writePreference(SIZE_BAR_COLOR_MODE_STORAGE_KEY, mode)
    this.publish()
  }

  recordScroll(top: number, left: number) {
    this.scroll = { top, left }
    if (this.persistTimer === undefined && this.ready) {
      this.persistTimer = window.setTimeout(() => {
        this.persistTimer = undefined
        this.persistWorkspace()
      }, 180)
    }
  }

  private restoreScroll(saved?: StorageWorkspaceState) {
    this.scroll = { top: saved?.scrollTop ?? 0, left: saved?.scrollLeft ?? 0 }
    this.scrollRequest = this.scroll
  }

  private buildWorkspaceState(): StorageWorkspaceState {
    const expandedKeys = new Set<string>()
    const visibleLimitByKey: Record<string, number> = {}
    collectWorkspaceTreeState(this.nodes, expandedKeys, visibleLimitByKey)
    return {
      version: 1, selectedEntryId: this.entryId, selectedRootKey: this.rootKey,
      currentRequest: this.request ? { ...this.request } : null,
      expandedKeys: this.restoring?.expandedKeys ?? [...expandedKeys],
      visibleLimitByKey: this.restoring?.visibleLimitByKey ?? visibleLimitByKey,
      rootVisibleLimit: this.rootLimit, scrollTop: this.restoring?.scrollTop ?? this.scroll.top,
      scrollLeft: this.restoring?.scrollLeft ?? this.scroll.left, updatedAt: Date.now(),
    }
  }

  private persistWorkspace() {
    if (this.ready && this.entryId) writePreference(this.storageKey, JSON.stringify(this.buildWorkspaceState()))
  }

  private async syncDeleteTask(entryId: string) {
    const version = this.deleteVersion
    try {
      const tasks = await fetchDeviceEntryDeleteTasks(entryId)
      if (version !== this.deleteVersion) return
      const running = tasks.find(task => isActiveDeleteStatus(task.status))
      if (running) this.pollDeleteTask(entryId, toActiveDeleteTask(running))
    } catch { /* A directory can still be browsed when delete task status is unavailable. */ }
  }

  private pollDeleteTask(entryId: string, initial: ActiveDeleteTask) {
    const version = ++this.deleteVersion
    this.activeDeleteTask = initial
    this.publish()
    void monitorPolledTask<ActiveDeleteTask>({
      initial,
      poll: async task => version === this.deleteVersion
        ? toActiveDeleteTask(await fetchDeviceEntryDeleteTask(entryId, task.id))
        : { ...task, status: 'unknown' },
      isRunning: task => isActiveDeleteStatus(task.status) && version === this.deleteVersion,
      getUpdatedAt: task => task.updatedAt,
      getError: task => task.status === 'failed' ? (task.errorMessage || '后台删除失败') : '',
      pollIntervalMs: 2500,
      idleTimeoutMs: 60_000,
      onUpdate: task => {
        if (version !== this.deleteVersion) return
        this.activeDeleteTask = task
        this.publish()
      },
    }).then(task => {
      if (version !== this.deleteVersion) return
      this.activeDeleteTask = task.status === 'completed' ? null : task
      if (task.status === 'completed') this.notice = { kind: 'status', message: '后台删除完成：' + task.name }
      if (task.status === 'partial_failed') this.notice = { kind: 'error', message: task.errorMessage || '后台删除部分完成，少数路径被跳过' }
      this.publish()
      if (task.status === 'completed' || task.status === 'partial_failed') void this.reload()
    }).catch(error => {
      if (version !== this.deleteVersion || !this.activeDeleteTask) return
      const message = errorMessage(error, '删除任务状态读取失败')
      const status = this.activeDeleteTask.status === 'failed' ? 'failed' : 'unknown'
      this.activeDeleteTask = { ...this.activeDeleteTask, status, errorMessage: message }
      this.notice = { kind: 'error', message }
      this.publish()
    })
  }

  async deleteNode(entryId: string, node: StorageNode) {
    if (this.isWechat || !entryId || entryId !== this.entryId || !canDeleteNode(node) || this.deleteSubmittingNodeId) return
    const version = ++this.deleteVersion
    this.deleteSubmittingNodeId = node.id
    this.notice = null
    this.publish()
    try {
      const { task } = await startDeviceEntryDelete(entryId, { ...node.request, recursive: node.isDir })
      if (version !== this.deleteVersion) return
      this.notice = { kind: 'status', message: '已提交后台删除：' + node.name }
      this.pollDeleteTask(entryId, toActiveDeleteTask(task))
    } catch (error) {
      if (version === this.deleteVersion) {
        this.notice = { kind: 'error', message: errorMessage(error, '删除失败') }
        void this.syncDeleteTask(entryId)
      }
    } finally {
      if (this.deleteSubmittingNodeId === node.id) {
        this.deleteSubmittingNodeId = ''
        this.publish()
      }
    }
  }
}

export function duplicateScopeKey(entryId: string, request: DeviceFileSelector) {
  return entryId + '::' + getRequestStateKey(request)
}
