import { createWorkspaceState } from '@/utils/workspaceState'
import axios from 'axios'
import api from '@/api'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import { isResourceExpanded, loadResourceExpansion, saveResourceExpansion } from '@/components/resource-explorer/resourceExpansion'
import { calendarGroupingLevels, groupingKey, groupingOptions, groupResourceNodes, type ResourceGroupingLevel, type ResourceGroupPath, type ResourceSortOrder } from '@/components/resource-explorer/resourceGrouping'
import { resourceAuthorAvatars, type ResourceAuthor } from './resourceAuthorAvatars'
import { bilibiliImportScope } from './bilibiliImportScope'
import type { SubtitleStage } from './subtitleStage'
export const videoResourceLabels = { bilibili: 'B 站视频', chan: '禅课视频', titan: '进击的巨人视频' }
export const folderDraftId = '__video-folder-draft__'
export function itemId(node: ResourceNode) { return node.resourceId ?? node.id }

function responseMessage(cause: unknown, fallback: string) {
  const detail = axios.isAxiosError(cause) ? cause.response?.data?.detail : undefined
  return typeof detail === 'string' && detail ? detail : fallback
}

export interface VideoResourcesModel {
  selectedId: string
  group: keyof typeof videoResourceLabels
  ownerId: string
  onOpen: (id: string) => void
}

type PromptOptions = {
  inputValue?: string
  inputPlaceholder?: string
  confirmButtonText?: string
  inputValidator?: (value: string) => true | string
}
type ResourcePrompt = PromptOptions & { title: string; message: string; submit: (value: string) => void | Promise<void> }
type Notice = { tone: 'info' | 'success' | 'error'; message: string }

export function createVideoResources(initial: VideoResourcesModel) {
  const state = createWorkspaceState()
  const { cell: ref, computed, watch } = state
  const { group, ownerId } = initial
  const selectedId = ref(initial.selectedId)
  let onOpen = initial.onOpen
  const requestScope = new AbortController()
  const { signal } = requestScope
  type Folder = { id: string; name: string; parent: string | null }
  type Video = { id: string; title: string; duration?: number; parent: string | null; owner?: ResourceAuthor; timeline_at?: number | null; published_at?: number | null; series?: { id: string; name: string }[]; manual_series?: string }
  const failedAvatars = ref(new Set<string>())
  const items = ref<Video[]>([]), folders = ref<Folder[]>([])
  const durations = computed(() => new Map(items.value.map(video => [video.id, video.duration])))
  const query = ref(''), error = ref(''), importing = ref(false), importMessage = ref('')
  const prompt = ref<ResourcePrompt | undefined>(undefined)
  const notice = ref<Notice | undefined>(undefined)
  let noticeTimer: ReturnType<typeof setTimeout> | undefined
  function showNotice(tone: Notice['tone'], message: string) {
    clearTimeout(noticeTimer)
    notice.value = { tone, message }
    noticeTimer = setTimeout(() => { notice.value = undefined }, 3000)
  }
  function completePrompt(value?: string) {
    const current = prompt.value
    prompt.value = undefined
    if (value !== undefined) void current?.submit(value)
  }
  const searchOpen = ref(false)
  const searchFocus = ref(0)
  function openSearch() {
    searchOpen.value = true
    searchFocus.value += 1
  }
  function closeSearch() {
    searchOpen.value = false
    query.value = ''
  }
  type FolderDraft = { parent: string | null; name: string; saving: boolean; error: string }
  const folderDraft = ref<FolderDraft | undefined>(undefined)
  const folderParent = computed(() => folderDraft.value?.parent)
  const folderFocus = ref(0)
  const folderDraftAncestors = computed(() => {
    const ancestors = new Set<string>()
    let parent = folderParent.value
    while (parent && !ancestors.has(parent)) {
      ancestors.add(parent)
      parent = folders.value.find(folder => folder.id === parent)?.parent
    }
    return ancestors
  })
  const search = computed(() => query.value.trim().toLowerCase())
  const expansionKey = `codeyun.resource-expansion:video-study:${group}:${ownerId}`
  const expansionChoices = ref(loadResourceExpansion(expansionKey))
  const revealed = ref(new Set<string>())
  const temporaryOpen = ref(new Set<string>())
  const searchChoices = ref(new Map<string, boolean>())
  watch(search, () => { searchChoices.value = new Map() })
  function temporarilyExpand(...ids: string[]) {
    temporaryOpen.value = new Set([...temporaryOpen.value, ...ids])
  }
  function toggleExpansion(path: ResourceNode[], open: boolean, reason?: 'drag-hover') {
    if (path.some(node => node.id === folderDraftId)) return
    if (search.value) {
      searchChoices.value = new Map([...searchChoices.value, ...path.map(node => [node.id, open] as const)])
    } else if (reason === 'drag-hover') {
      temporarilyExpand(...path.map(node => node.id))
    } else {
      const temporary = new Set(temporaryOpen.value)
      const choices = new Map(expansionChoices.value)
      for (const node of path) {
        temporary.delete(node.id)
        choices.set(node.id, open)
      }
      temporaryOpen.value = temporary
      expansionChoices.value = choices
      saveResourceExpansion(expansionKey, choices)
    }
  }
  type ChanProgress = { total: number; completed: number; failed: number; processed_seconds: number; total_seconds: number; order: string; current: { title: string; path: string; offset: number; duration: number } | null; folders: { name: string; completed: number; total: number }[] }
  type OcrProgress = { total: number; checked: number; corrected: number; no_burned_subtitles: number; review_required: number; failed: number; retry: number; pending: number; order: string; subtitle_stages?: Record<string, SubtitleStage>; current: { title: string; path: string; status: string; sampled_frames: number; total_frames: number; ocr_frames: number } | null }
  const progress = ref<ChanProgress | undefined>(undefined)
  const ocrProgress = ref<OcrProgress | undefined>(undefined)
  let progressTimer: ReturnType<typeof setTimeout> | undefined
  async function refreshProgress() {
    if (!alive) return
    if (group === 'chan') try { progress.value = (await api.get('/video-study/groups/chan/transcription-progress', { signal })).data } catch { /* Retain the last readable snapshot during restart. */ }
    try { ocrProgress.value = (await api.get(`/video-study/groups/${group}/ocr-progress`, { signal })).data } catch { /* Retain the last readable snapshot during restart. */ }
    if (alive) progressTimer = setTimeout(() => void refreshProgress(), 20000)
  }
  const destination = ref<string | null>(null)
  type GroupScope = { parent: string | null; path: ResourceGroupPath }
  const menu = ref<{ x: number; y: number; node: ResourceNode | null; scope: GroupScope; scrollTop: number } | undefined>(undefined)
  const submenu = ref<{ kind: 'grouping' | 'order'; trigger: HTMLElement; focus: boolean } | undefined>(undefined)
  const preferencesKey = `codeyun.resource-grouping:video-study:${group}:${ownerId}`
  const orderKey = `codeyun.resource-order:video-study:${group}:${ownerId}`
  function readPreferences<T>(key: string): Record<string, T> {
    try { return JSON.parse(localStorage.getItem(key) ?? '{}') ?? {} }
    catch { return {} }
  }
  const preferences = ref(readPreferences<string>(preferencesKey))
  const orderChoices = ref(readPreferences<ResourceSortOrder>(orderKey))
  const timestamp = (video: Video) => video.timeline_at ?? video.published_at
  const { year, month } = calendarGroupingLevels(timestamp, 'Asia/Shanghai')
  const hasAuthors = computed(() => items.value.some(video => video.owner?.mid && video.owner.name))
  const levels: ResourceGroupingLevel<Video>[] = [
    { id: 'author', label: '按作者', missingLabel: '作者未知', available: () => hasAuthors.value, buckets: video => video.owner?.mid && video.owner.name ? [{ key: String(video.owner.mid), label: video.owner.name }] : [] },
    { id: 'series', label: '按系列', missingLabel: '未归入系列', buckets: video => (video.series ?? []).map(series => ({ key: series.id, label: series.name })) },
    year, month,
  ]
  function viewAt(parent: string | null, path: ResourceGroupPath) {
    return preferences.value[groupingKey(parent, path)] ?? (parent === null && !path.length ? (hasAuthors.value ? 'author' : 'year')
      : parent === null && path.length === 1 && path[0]?.[0] === 'author' ? 'year' : 'flat')
  }
  const menuOptions = computed(() => menu.value ? [{ id: 'flat', label: '平铺' }, ...groupingOptions(levels, menu.value.scope.path)] : [])
  const batchScope = computed(() => group === 'bilibili' && menu.value?.node?.kind === 'directory'
    ? bilibiliImportScope(menu.value.scope, folders.value, items.value) : undefined)
  function orderAt(parent: string | null, path: ResourceGroupPath): ResourceSortOrder {
    return orderChoices.value[groupingKey(parent, path)] === 'desc' ? 'desc' : 'asc'
  }
  function setOrder(scope: GroupScope, order: ResourceSortOrder, node: ResourceNode | null) {
    orderChoices.value = { ...orderChoices.value, [groupingKey(scope.parent, scope.path)]: order }
    try { localStorage.setItem(orderKey, JSON.stringify(orderChoices.value)) } catch { /* Preferences remain usable in memory. */ }
    if (node) temporarilyExpand(node.id)
    closeMenu()
  }
  function setView(scope: GroupScope, view: string, node: ResourceNode | null) {
    preferences.value = { ...preferences.value, [groupingKey(scope.parent, scope.path)]: view }
    try { localStorage.setItem(preferencesKey, JSON.stringify(preferences.value)) } catch { /* Preferences remain usable in memory. */ }
    if (node) temporarilyExpand(node.id)
    closeMenu()
    revealSelection()
  }
  function videoNode(video: Video): ResourceNode { return { id: video.id, name: video.title, kind: 'file' } }
  function videoMatches(video: Video, query: string) { return !query || `${video.title} ${video.id}`.toLowerCase().includes(query) }
  function compareVideos(first: Video, second: Video, order: ResourceSortOrder) {
    const firstTime = timestamp(first) || Infinity
    const secondTime = timestamp(second) || Infinity
    const direction = order === 'desc' ? -1 : 1
    return Number(firstTime === Infinity) - Number(secondTime === Infinity)
      || direction * ((firstTime - secondTime) || first.title.localeCompare(second.title, 'zh-CN', { numeric: true }))
  }
  function buildTree(search: string) {
    const scopes = new Map<string, GroupScope>()
    const isExpanded = (id: string) => isResourceExpanded(id, expansionChoices.value, revealed.value, temporaryOpen.value, search ? searchChoices.value : undefined)
    const build = (parent: string | null, filter: string): ResourceNode[] => {
      const direct = items.value.filter(video => video.parent === parent)
      const directories: ResourceNode[] = folders.value.filter(folder => folder.parent === parent).flatMap(folder => {
        const nameMatches = !!filter && folder.name.toLowerCase().includes(filter)
        const children = build(folder.id, nameMatches ? '' : filter)
        return !filter || children.length || nameMatches
          ? [{ id: folder.id, name: folder.name, kind: 'directory', children, expanded: folderDraftAncestors.value.has(folder.id) || isExpanded(folder.id), compact: false }] : []
      })
      const direction = orderAt(parent, []) === 'desc' ? -1 : 1
      directories.sort((first, second) => direction * first.name.localeCompare(second.name, 'zh-CN', { numeric: true }))
      if (folderParent.value === parent) directories.push({ id: folderDraftId, name: '新建目录', kind: 'directory', compact: false })
      const videos = groupResourceNodes(direct, {
        scope: parent, levels, viewAt: path => viewAt(parent, path), orderAt: path => orderAt(parent, path), toNode: videoNode, query: filter, matches: videoMatches,
        isExpanded, compare: compareVideos,
        onGroup: (id, path) => scopes.set(id, { parent, path }),
      })
      return [...directories, ...videos]
    }
    return { nodes: build(null, search), scopes }
  }
  const tree = computed(() => buildTree(search.value))
  const avatars = computed(() => {
    const authorGroups = new Map<string, number>()
    for (const [id, { path }] of tree.value.scopes) {
      const [level, key] = path[path.length - 1] ?? []
      if (level === 'author' && key) authorGroups.set(id, Number(key))
    }
    return resourceAuthorAvatars(tree.value.nodes, items.value, folders.value, authorGroups)
  })
  function avatarFailed(url: string) {
    if (url && !failedAvatars.value.has(url)) failedAvatars.value = new Set([...failedAvatars.value, url])
  }
  const lastOpenedRow = ref('')
  function selectionPath(nodes: ResourceNode[], id: string, preferredRow?: string): ResourceNode[] {
    for (const node of nodes) {
      if (node.kind === 'file' && itemId(node) === id && (!preferredRow || node.id === preferredRow)) return [node]
      if (node.children?.length) {
        const child = selectionPath(node.children, id, preferredRow)
        if (child.length) return [node, ...child]
      }
    }
    return []
  }
  function selectedPath(nodes: ResourceNode[]) {
    const preferred = lastOpenedRow.value ? selectionPath(nodes, selectedId.value, lastOpenedRow.value) : []
    return preferred.length ? preferred : selectionPath(nodes, selectedId.value)
  }
  const selectedRowId = computed(() => {
    const path = selectedPath(tree.value.nodes)
    return path[path.length - 1]?.id
  })
  function openVideo(node: ResourceNode) { lastOpenedRow.value = node.id; onOpen(itemId(node)) }
  function revealSelection() {
    const nodes = search.value ? buildTree('').nodes : tree.value.nodes
    const ancestors = selectedPath(nodes).filter(node => node.kind === 'directory' && !revealed.value.has(node.id))
    if (ancestors.length) revealed.value = new Set([...revealed.value, ...ancestors.map(node => node.id)])
  }
  watch(selectedId, revealSelection)
  function accept(data: { items: Video[]; folders: Folder[] }) { items.value = data.items; folders.value = data.folders; revealSelection() }
  async function load() {
    if (signal.aborted) return
    error.value = ''
    try { accept((await api.get(`/video-study/groups/${group}`, { signal })).data) }
    catch { if (!signal.aborted) error.value = '资源加载失败' }
  }
  async function change(action: string, item_id = '', name = '', parent: string | null = null, onError = (message: string) => { error.value = message }) {
    if (signal.aborted) return false
    try { accept((await api.post(`/video-study/groups/${group}`, { action, item_id, name, parent }, { signal })).data); return true }
    catch (cause) {
      if (!signal.aborted) onError(responseMessage(cause, '操作失败'))
      return false
    }
  }
  function scopeOf(node: ResourceNode | null): GroupScope {
    if (node?.id === folderDraftId) return { parent: folderDraft.value?.parent ?? null, path: [] }
    if (node?.virtual) return tree.value.scopes.get(node.id) ?? { parent: null, path: [] }
    return { parent: node?.kind === 'directory' ? node.id : node ? items.value.find(video => video.id === itemId(node))?.parent ?? null : null, path: [] }
  }
  function parentOf(node: ResourceNode | null) { return scopeOf(node).parent }
  function select(nodes: ResourceNode[]) { destination.value = parentOf(nodes[0] ?? null) }
  function folder(parent: string | null) {
    closeMenu()
    if (!folderDraft.value) folderDraft.value = { parent, name: '', saving: false, error: '' }
    folderFocus.value += 1
  }
  async function finishFolderDraft() {
    const draft = folderDraft.value
    if (!draft || draft.saving) return
    const name = draft.name.trim()
    if (!name) { folderDraft.value = undefined; return }
    const saving = { ...draft, saving: true, error: '' }
    folderDraft.value = saving
    if (await change('create', '', name, draft.parent, message => {
      folderDraft.value = { ...saving, error: message, saving: false }
      showNotice('error', message)
    })) {
      temporarilyExpand(...folderDraftAncestors.value)
      folderDraft.value = undefined
    }
  }
  function folderDraftKey(event: { key: string; preventDefault(): void }) {
    if (event.key === 'Enter') { event.preventDefault(); void finishFolderDraft() }
    if (event.key === 'Escape' && !folderDraft.value?.saving) { event.preventDefault(); folderDraft.value = undefined }
  }
  function rename(node: ResourceNode) {
    if (node.kind !== 'directory' || node.virtual || node.id === folderDraftId) return
    prompt.value = { title: '重命名', message: '目录名称', inputValue: node.name, async submit(value) { await change('rename', node.id, value) } }
  }
  function context(event: MouseEvent, node: ResourceNode | null = null) {
    event.preventDefault(); event.stopPropagation()
    if (node?.id === folderDraftId) return
    closeSubmenu()
    const list = event.target instanceof Element ? event.target.closest('.resource-list') : null
    menu.value = { x: event.clientX, y: event.clientY, node, scope: scopeOf(node), scrollTop: list?.scrollTop ?? 0 }
  }
  function openSubmenu(kind: 'grouping' | 'order', trigger: HTMLElement, focus = false) {
    if (menu.value && (submenu.value?.kind !== kind || focus)) submenu.value = { kind, trigger, focus }
  }
  function closeSubmenu(returnFocus = false) {
    if (returnFocus) submenu.value?.trigger.focus({ preventScroll: true })
    submenu.value = undefined
  }
  function editSeries(node: ResourceNode) {
    closeMenu()
    const video = items.value.find(item => item.id === itemId(node))
    if (!video) return
    prompt.value = {
      title: '自订系列', message: '留空可清除自订系列。', inputValue: video.manual_series ?? '',
      inputValidator: name => name.trim().length <= 120 || '系列名称过长', async submit(value) { await change('set-series', video.id, value) }
    }
  }
  async function refreshCollection(node: ResourceNode) {
    if (signal.aborted) return
    closeMenu()
    try {
      const { data } = await api.post(`/video-study/${encodeURIComponent(itemId(node))}/collection/refresh`, undefined, { signal })
      if (signal.aborted) return
      if (data.collection) { await load(); if (!signal.aborted) showNotice('success', `已同步合集：${data.collection.name}`) }
      else showNotice('info', 'B 站未返回该视频的合集')
    } catch { if (!signal.aborted) showNotice('error', '同步 B 站合集失败，请稍后重试') }
  }
  const canDrag = (node: ResourceNode) => !node.virtual && node.id !== folderDraftId
  const canDrop = (source: ResourceNode, target: ResourceNode | null) => itemId(source) !== target?.id
    && !source.virtual && !target?.virtual && target?.id !== folderDraftId
  async function move(sources: ResourceNode[], target: ResourceNode | null) {
    if (target?.virtual) return
    for (const id of new Set(sources.filter(node => !node.virtual).map(itemId))) await change('move', id, '', target?.id ?? null)
    if (target) temporarilyExpand(target.id)
  }
  function command(command: string, selection: ResourceNode[], target: ResourceNode | null) {
    if (command === 'new-folder') void folder(parentOf(target))
    if (command === 'rename' && selection[0]) void rename(selection[0])
    if (command === 'delete') for (const node of selection.filter(n => n.kind === 'directory' && !n.virtual && n.id !== folderDraftId)) void change('delete', node.id)
  }
  let timer: ReturnType<typeof setTimeout> | undefined, alive = true
  const legacyTaskKey = 'codeyun.video-study.import'
  const taskKey = `${legacyTaskKey}:${encodeURIComponent(ownerId)}`
  function readTask(key: string) {
    try { return localStorage.getItem(key) } catch { return null }
  }
  function keepTask(runId: string) {
    try {
      if (runId) localStorage.setItem(taskKey, runId)
      else localStorage.removeItem(taskKey)
    } catch { /* The current workspace can still poll. */ }
  }
  async function poll(runId: string, legacy = false) {
    if (!alive) return
    try {
      const { data } = await api.get(`/video-study/imports/${encodeURIComponent(runId)}`, { signal })
      if (!alive) return
      if (legacy) {
        // The import API confirms that the previous unscoped job belongs to this account.
        keepTask(runId)
        try { if (readTask(legacyTaskKey) === runId) localStorage.removeItem(legacyTaskKey) } catch { }
        legacy = false
      }
      importMessage.value = data.stage === 'waiting-resource' ? '正在等待导入…' : data.message || '正在读取视频信息…'
      if (data.status === 'succeeded') {
        keepTask(''); importing.value = false; importMessage.value = ''
        await load()
        if (alive && data.job_type === 'video_study_batch_import') {
          const { total, created, existing } = data.result
          showNotice('success', total ? `新增 ${created} 个视频，跳过已导入的 ${existing} 个` : '这个范围内没有视频')
        }
        return
      }
      if (['failed', 'cancelled', 'interrupted'].includes(data.status)) { keepTask(''); importing.value = false; error.value = data.error || data.message || '导入失败，请重试'; return }
    } catch (error) {
      if (!alive) return
      if (axios.isAxiosError(error) && error.response?.status === 404) {
        if (!legacy) keepTask('')
        importing.value = false
        importMessage.value = ''
        return
      }
      importMessage.value = '连接中，稍后继续查询…'
    }
    if (alive) timer = setTimeout(() => void poll(runId, legacy), 2500)
  }
  function add() {
    if (importing.value) return
    prompt.value = {
      title: '新视频', message: '粘贴 B 站视频链接或 BV 号', inputPlaceholder: 'https://www.bilibili.com/video/BV…',
      confirmButtonText: '导入', submit: value => submitImport('/video-study/imports', { url: value, parent: destination.value })
    }
  }
  async function submitImport(endpoint: string, payload: object) {
    if (!alive || importing.value) return
    importing.value = true; error.value = ''; importMessage.value = '正在提交…'
    try { const { data } = await api.post(endpoint, payload); keepTask(data.id); void poll(data.id) }
    catch (cause) {
      if (!alive) return
      importing.value = false; importMessage.value = ''
      error.value = responseMessage(cause, '提交失败，请稍后重试')
    }
  }
  function batchImport() {
    const scope = batchScope.value
    if (!scope) return
    closeMenu()
    void submitImport('/video-study/batch-imports', scope)
  }

  function closeMenu() { closeSubmenu(); menu.value = undefined }
  function outsideMenu(event: PointerEvent) {
    if (!(event.target instanceof Element && event.target.closest('.video-resource-menu'))) closeMenu()
  }
  function key(event: KeyboardEvent) {
    if (event.key === 'Escape' && !event.defaultPrevented) {
      if (submenu.value) closeSubmenu(true)
      else closeMenu()
    }
  }
  function start() {
    void load()
    void refreshProgress()
    document.addEventListener('pointerdown', outsideMenu)
    document.addEventListener('keydown', key)
    window.addEventListener('resize', closeMenu)
    if (group === 'bilibili') {
      const owned = readTask(taskKey)
      const run = owned || readTask(legacyTaskKey)
      if (run) {
        importing.value = true
        void poll(run, !owned)
      }
    }
  }
  function dispose() {
    alive = false
    requestScope.abort()
    clearTimeout(timer)
    clearTimeout(progressTimer)
    document.removeEventListener('pointerdown', outsideMenu)
    document.removeEventListener('keydown', key)
    window.removeEventListener('resize', closeMenu)
    clearTimeout(noticeTimer)
    state.dispose()
    listeners.clear()
  }

  const view = computed(() => ({
    tree: tree.value, selectedRowId: selectedRowId.value, avatars: avatars.value, failedAvatars: failedAvatars.value,
    search: search.value, query: query.value, searchOpen: searchOpen.value, searchFocus: searchFocus.value,
    folderDraft: folderDraft.value, folderFocus: folderFocus.value, importing: importing.value,
    error: error.value, importMessage: importMessage.value, progress: progress.value, ocrProgress: ocrProgress.value,
    stages: ocrProgress.value?.subtitle_stages, itemCount: items.value.length, durations: durations.value, menu: menu.value,
    submenu: submenu.value, batchImportAvailable: !!batchScope.value, menuOptions: menuOptions.value,
    prompt: prompt.value, notice: notice.value,
  }))
  let snapshot = view.value
  const listeners = new Set<() => void>()
  watch(view, next => {
    snapshot = next
    for (const listener of listeners) listener()
  }, { phase: 'afterRender' })

  return {
    start, dispose, getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    update(videoId: string, open: VideoResourcesModel['onOpen']) { selectedId.value = videoId; onOpen = open },
    setSearch(value: string) { query.value = value }, openSearch, closeSearch, rename,
    setFolderName(name: string) { if (folderDraft.value) folderDraft.value = { ...folderDraft.value, name, error: '' } },
    finishFolderDraft, folderDraftKey, canDrag, canDrop,
    openVideo, select, toggleExpansion, move, command, context, closeSubmenu, openSubmenu,
    closeMenuAfterScroll(scrollTop: number) { if (menu.value && menu.value.scrollTop !== scrollTop) closeMenu() },
    editSeries, refreshCollection, folder, batchImport, viewAt, setView, orderAt, setOrder, add, load, avatarFailed,
    completePrompt,
  }
}

export type VideoResourcesController = ReturnType<typeof createVideoResources>

