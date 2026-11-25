<script setup lang="ts">
import { computed, nextTick, onMounted, onBeforeUnmount, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import api from '@/api'
import { VueResourceExplorerHost } from '@/components/resource-explorer/VueResourceExplorerHost'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import { isResourceExpanded, loadResourceExpansion, saveResourceExpansion } from '@/components/resource-explorer/resourceExpansion'
import { calendarGroupingLevels, groupingKey, groupingOptions, groupResourceNodes, type ResourceGroupingLevel, type ResourceGroupPath, type ResourceSortOrder } from '@/components/resource-explorer/resourceGrouping'
import { resourceAuthorAvatars, type ResourceAuthor } from './resourceAuthorAvatars'
import { transcriptSearch } from './transcriptSearch'
import { bilibiliImportScope } from './bilibiliImportScope'
import VideoDurationBar from './VideoDurationBar.vue'
import { subtitleStageLabels, type SubtitleStage } from './subtitleStage'
const props = defineProps<{ selectedId: string; group: 'bilibili' | 'chan' | 'titan'; ownerId?: string; positions: Readonly<Record<string, number>> }>()
const requestScope = new AbortController()
const { signal } = requestScope
const resourceLabels = {bilibili:'B 站视频', chan:'禅课视频', titan:'进击的巨人视频'}
const emit = defineEmits<{ open: [id: string] }>()
type Folder = { id: string; name: string; parent: string | null }
type Video = { id: string; title: string; duration?: number; parent: string | null; owner?: ResourceAuthor; timeline_at?: number | null; published_at?: number | null; series?: {id: string; name: string}[]; manual_series?: string }
const failedAvatars = ref(new Set<string>())
const items = ref<Video[]>([]), folders = ref<Folder[]>([])
const durations = computed(() => new Map(items.value.map(video => [video.id, video.duration])))
const query = ref(''), error = ref(''), importing = ref(false), importMessage = ref('')
const searchOpen = ref(false)
const searchInput = ref<HTMLInputElement>()
const resourceList = ref<HTMLElement>()
async function openSearch() {
 searchOpen.value = true
 await nextTick()
 searchInput.value?.focus()
 searchInput.value?.select()
}
function closeSearch(event: KeyboardEvent) {
 if (!searchOpen.value || event.defaultPrevented || event.isComposing) return
 if (event.target instanceof HTMLInputElement && event.target !== searchInput.value) return
 event.preventDefault()
 event.stopPropagation()
 searchOpen.value = false
 query.value = ''
 resourceList.value?.querySelector<HTMLElement>('[role="tree"]')?.focus()
}
const folderDraftId = '__video-folder-draft__'
const folderDraft = ref<{ parent: string | null; name: string; saving: boolean; error: string }>()
const folderDraftInput = ref<HTMLInputElement>()
watch(folderDraftInput, input => input?.focus(), { flush: 'post' })
const folderDraftAncestors = computed(() => {
 const ancestors = new Set<string>()
 let parent = folderDraft.value?.parent
 while (parent && !ancestors.has(parent)) {
  ancestors.add(parent)
  parent = folders.value.find(folder => folder.id === parent)?.parent
 }
 return ancestors
})
const search = computed(() => query.value.trim().toLowerCase())
const expansionKey = computed(() => `codeyun.resource-expansion:video-study:${props.group}:${props.ownerId ?? 'owner'}`)
const expansionChoices = ref(new Map<string, boolean>())
const revealed = ref(new Set<string>())
const temporaryOpen = ref(new Set<string>())
const searchChoices = ref(new Map<string, boolean>())
watch(expansionKey, key => {
 expansionChoices.value = loadResourceExpansion(key)
 revealed.value.clear()
 temporaryOpen.value.clear()
 searchChoices.value.clear()
}, { immediate: true })
watch(search, () => searchChoices.value.clear())
function toggleExpansion(path: ResourceNode[], open: boolean, reason?: 'drag-hover') {
 if (path.some(node => node.id === folderDraftId)) return
 if (search.value) {
  for (const node of path) searchChoices.value.set(node.id, open)
 } else if (reason === 'drag-hover') {
  for (const node of path) temporaryOpen.value.add(node.id)
 } else {
  for (const node of path) {
   temporaryOpen.value.delete(node.id)
   expansionChoices.value.set(node.id, open)
  }
  saveResourceExpansion(expansionKey.value, expansionChoices.value)
 }
}
type ChanProgress = {total:number;completed:number;failed:number;processed_seconds:number;total_seconds:number;order:string;current:{title:string;path:string;offset:number;duration:number}|null;folders:{name:string;completed:number;total:number}[]}
type OcrProgress = {total:number;checked:number;corrected:number;no_burned_subtitles:number;review_required:number;failed:number;retry:number;pending:number;order:string;subtitle_stages?:Record<string, SubtitleStage>;current:{title:string;path:string;status:string;sampled_frames:number;total_frames:number;ocr_frames:number}|null}
const progress = ref<ChanProgress>()
const ocrProgress = ref<OcrProgress>()
function subtitleStage(node: ResourceNode): SubtitleStage {
 return ocrProgress.value?.subtitle_stages?.[itemId(node)] ?? 'unprocessed'
}
function subtitleUnfinished(node: ResourceNode) { return node.kind === 'file' && subtitleStage(node) !== 'complete' }
let progressTimer: ReturnType<typeof setTimeout> | undefined
function durationLabel(t:number) { return `${Math.floor(t/3600)}:${String(Math.floor(t/60)%60).padStart(2,'0')}:${String(Math.floor(t)%60).padStart(2,'0')}` }
async function refreshProgress() {
 if(!alive)return
 if(props.group==='chan') try {progress.value=(await api.get('/video-study/groups/chan/transcription-progress', { signal })).data} catch { /* Retain the last readable snapshot during restart. */ }
 try {ocrProgress.value=(await api.get(`/video-study/groups/${props.group}/ocr-progress`, { signal })).data} catch { /* Retain the last readable snapshot during restart. */ }
 if(alive)progressTimer=setTimeout(()=>void refreshProgress(),20000)
}
const destination = ref<string | null>(null)
type GroupScope = { parent: string | null; path: ResourceGroupPath }
const menu = ref<{ x: number; y: number; node: ResourceNode | null; scope: GroupScope }>()
const menuElement = ref<HTMLElement>()
const submenuElement = ref<HTMLElement>()
const submenu = ref<{ kind: 'grouping' | 'order'; position: { left: string; top: string } }>()
const submenuEntries = [{kind:'grouping', label:'分组视图'}, {kind:'order', label:'排序'}] as const
let submenuTrigger: HTMLElement | undefined
const preferencesKey = computed(() => `codeyun.resource-grouping:video-study:${props.group}:${props.ownerId ?? 'owner'}`)
const orderKey = computed(() => `codeyun.resource-order:video-study:${props.group}:${props.ownerId ?? 'owner'}`)
const preferences = ref<Record<string, string>>({})
const orderChoices = ref<Record<string, ResourceSortOrder>>({})
watch(preferencesKey, key => {
 try { preferences.value = JSON.parse(localStorage.getItem(key) ?? '{}') ?? {} }
 catch { preferences.value = {} }
}, { immediate: true })
watch(orderKey, key => {
 try { orderChoices.value = JSON.parse(localStorage.getItem(key) ?? '{}') ?? {} }
 catch { orderChoices.value = {} }
}, { immediate: true })
const timestamp = (video: Video) => video.timeline_at ?? video.published_at
const { year, month } = calendarGroupingLevels(timestamp, 'Asia/Shanghai')
const hasAuthors = computed(() => items.value.some(video => video.owner?.mid && video.owner.name))
const levels: ResourceGroupingLevel<Video>[] = [
 { id:'author', label:'按作者', missingLabel:'作者未知', available: () => hasAuthors.value, buckets: video => video.owner?.mid && video.owner.name ? [{key:String(video.owner.mid), label:video.owner.name}] : [] },
 { id:'series', label:'按系列', missingLabel:'未归入系列', buckets: video => (video.series ?? []).map(series => ({key:series.id, label:series.name})) },
 year, month,
]
function viewAt(parent: string | null, path: ResourceGroupPath) {
 return preferences.value[groupingKey(parent, path)] ?? (parent === null && !path.length ? (hasAuthors.value ? 'author' : 'year')
  : parent === null && path.length === 1 && path[0]?.[0] === 'author' ? 'year' : 'flat')
}
const menuOptions = computed(() => menu.value ? [{id:'flat', label:'平铺'}, ...groupingOptions(levels, menu.value.scope.path)] : [])
const batchScope = computed(() => props.group === 'bilibili' && menu.value?.node?.kind === 'directory'
 ? bilibiliImportScope(menu.value.scope, folders.value, items.value) : undefined)
const orderOptions = [{id:'asc', label:'升序'}, {id:'desc', label:'降序'}] as const
function orderAt(parent: string | null, path: ResourceGroupPath): ResourceSortOrder {
 return orderChoices.value[groupingKey(parent, path)] === 'desc' ? 'desc' : 'asc'
}
function setOrder(scope: GroupScope, order: ResourceSortOrder, node: ResourceNode | null) {
 orderChoices.value = { ...orderChoices.value, [groupingKey(scope.parent, scope.path)]: order }
 try { localStorage.setItem(orderKey.value, JSON.stringify(orderChoices.value)) } catch {}
 if (node) temporaryOpen.value.add(node.id)
 closeMenu()
}
function setView(scope: GroupScope, view: string, node: ResourceNode | null) {
 preferences.value = { ...preferences.value, [groupingKey(scope.parent, scope.path)]: view }
 try { localStorage.setItem(preferencesKey.value, JSON.stringify(preferences.value)) } catch {}
 if (node) temporaryOpen.value.add(node.id)
 closeMenu()
 revealSelection()
}
function itemId(node: ResourceNode) { return node.resourceId ?? node.id }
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
    ? [{id:folder.id, name:folder.name, kind:'directory', children, expanded:folderDraftAncestors.value.has(folder.id) || isExpanded(folder.id), compact:false}] : []
  })
  const direction = orderAt(parent, []) === 'desc' ? -1 : 1
  directories.sort((first, second) => direction * first.name.localeCompare(second.name, 'zh-CN', { numeric: true }))
  if (folderDraft.value?.parent === parent) directories.push({ id:folderDraftId, name:'新建目录', kind:'directory', compact:false })
  const videos = groupResourceNodes(direct, {
   scope: parent, levels, viewAt: path => viewAt(parent, path), orderAt: path => orderAt(parent, path), toNode: videoNode, query: filter, matches: videoMatches,
   isExpanded, compare: compareVideos,
   onGroup: (id, path) => scopes.set(id, {parent, path}),
  })
  return [...directories, ...videos]
 }
 return { nodes: build(null, search), scopes }
}
const tree = computed(() => buildTree(search.value))
const avatars = computed(() => {
 const authorGroups = new Map<string, number>()
 for (const [id, {path}] of tree.value.scopes) {
  const [level, key] = path[path.length - 1] ?? []
  if (level === 'author' && key) authorGroups.set(id, Number(key))
 }
 return resourceAuthorAvatars(tree.value.nodes, items.value, folders.value, authorGroups)
})
function avatar(node: ResourceNode) {
 const author = avatars.value.get(node.id)
 return author && !failedAvatars.value.has(author.face) ? author : undefined
}
function avatarFailed(event: Event) {
 const url = (event.currentTarget as HTMLImageElement).getAttribute('src')
 if (url) failedAvatars.value.add(url)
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
 const preferred = lastOpenedRow.value ? selectionPath(nodes, props.selectedId, lastOpenedRow.value) : []
 return preferred.length ? preferred : selectionPath(nodes, props.selectedId)
}
const selectedRowId = computed(() => {
 const path = selectedPath(tree.value.nodes)
 return path[path.length - 1]?.id
})
function openVideo(node: ResourceNode) { lastOpenedRow.value = node.id; emit('open', itemId(node)) }
function revealSelection() {
 const nodes = search.value ? buildTree('').nodes : tree.value.nodes
 for (const node of selectedPath(nodes)) if (node.kind === 'directory') revealed.value.add(node.id)
}
watch([() => props.selectedId, expansionKey], revealSelection)
function accept(data: {items: Video[]; folders: Folder[]}) { items.value=data.items; folders.value=data.folders; revealSelection() }
async function load() {
 if (signal.aborted) return
 error.value=''
 try { accept((await api.get(`/video-study/groups/${props.group}`, { signal })).data) }
 catch { if (!signal.aborted) error.value='资源加载失败' }
}
async function change(action: string, item_id = '', name = '', parent: string | null = null, onError = (message: string) => { error.value=message }) {
 if (signal.aborted) return false
 try { accept((await api.post(`/video-study/groups/${props.group}`, {action,item_id,name,parent}, { signal })).data); return true }
 catch(e:any) {if (!signal.aborted) onError(e.response?.data?.detail || '操作失败');return false}
}
function scopeOf(node: ResourceNode | null): GroupScope {
 if (node?.id === folderDraftId) return {parent:folderDraft.value?.parent ?? null, path:[]}
 if (node?.virtual) return tree.value.scopes.get(node.id) ?? {parent:null, path:[]}
 return {parent:node?.kind === 'directory' ? node.id : node ? items.value.find(video => video.id === itemId(node))?.parent ?? null : null, path:[]}
}
function parentOf(node: ResourceNode | null) { return scopeOf(node).parent }
function select(nodes: ResourceNode[]) { destination.value=parentOf(nodes[0] ?? null) }
async function folder(parent: string | null) {
 closeMenu()
 if (!folderDraft.value) folderDraft.value = {parent, name:'', saving:false, error:''}
 await nextTick()
 folderDraftInput.value?.focus()
}
async function finishFolderDraft() {
 const draft = folderDraft.value
 if (!draft || draft.saving) return
 const name = draft.name.trim()
 if (!name) { folderDraft.value = undefined; return }
 draft.saving = true
 draft.error = ''
 if (await change('create','',name,draft.parent,message => { draft.error = message; ElMessage.error(message) })) {
  for (const ancestor of folderDraftAncestors.value) temporaryOpen.value.add(ancestor)
  folderDraft.value = undefined
 } else {
  draft.saving = false
 }
}
function folderDraftKey(event: KeyboardEvent) {
 if (event.isComposing || event.keyCode === 229) return
 if (event.key === 'Enter') { event.preventDefault(); void finishFolderDraft() }
 if (event.key === 'Escape' && !folderDraft.value?.saving) { event.preventDefault(); folderDraft.value = undefined }
}
async function rename(node:ResourceNode) {
 if(node.kind!=='directory'||node.virtual||node.id===folderDraftId)return
 try {const {value}=await ElMessageBox.prompt('目录名称','重命名',{inputValue:node.name});await change('rename',node.id,value)}catch{}
}
async function context(event:MouseEvent,node:ResourceNode|null=null) {
 event.preventDefault();event.stopPropagation()
 if(node?.id===folderDraftId)return
 closeSubmenu()
 menu.value={x:event.clientX,y:event.clientY,node,scope:scopeOf(node)}
 await nextTick()
 if (menu.value && menuElement.value) {
  const bounds = menuElement.value.getBoundingClientRect()
  menu.value.x = Math.max(4, Math.min(menu.value.x, innerWidth - bounds.width - 4))
  menu.value.y = Math.max(4, Math.min(menu.value.y, innerHeight - bounds.height - 4))
  menuElement.value.querySelector('button')?.focus({ preventScroll:true })
 }
}
async function openSubmenu(kind: 'grouping' | 'order', event: Event, focusOption = false) {
 const parentMenu = menu.value
 const trigger = event.currentTarget as HTMLElement
 if (!parentMenu) return
 submenuTrigger = trigger
 if (submenu.value?.kind !== kind) submenu.value = { kind, position:{ left:`${parentMenu.x}px`, top:`${parentMenu.y}px` } }
 await nextTick()
 if (menu.value !== parentMenu || submenu.value?.kind !== kind || !menuElement.value || !submenuElement.value) return
 const parent = menuElement.value.getBoundingClientRect()
 const { top } = trigger.getBoundingClientRect()
 const { width, height } = submenuElement.value.getBoundingClientRect()
 const preferred = parent.right + width <= innerWidth - 4 ? parent.right - 1 : parent.left - width + 1
 submenu.value.position = {
  left:`${Math.max(4, Math.min(preferred, innerWidth - width - 4))}px`,
  top:`${Math.max(4, Math.min(top - 4, innerHeight - height - 4))}px`,
 }
 if (focusOption) (submenuElement.value.querySelector<HTMLButtonElement>('[aria-checked="true"]') ?? submenuElement.value.querySelector('button'))?.focus({ preventScroll:true })
}
function closeSubmenu(returnFocus = false) {
 submenu.value = undefined
 if (returnFocus) submenuTrigger?.focus({ preventScroll:true })
 submenuTrigger = undefined
}
function submenuKeys(event: KeyboardEvent) {
 if (event.key === 'ArrowLeft') { event.preventDefault(); closeSubmenu(true); return }
 if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
 const options = [...(submenuElement.value?.querySelectorAll('button') ?? [])]
 if (!options.length) return
 event.preventDefault()
 const index = options.findIndex(option => option === event.target)
 options[(index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length]?.focus()
}
async function editSeries(node: ResourceNode) {
 closeMenu()
 const video = items.value.find(item => item.id === itemId(node))
 if (!video) return
 try {
  const {value} = await ElMessageBox.prompt('留空可清除自订系列。','自订系列',{
   inputValue:video.manual_series ?? '', inputValidator:name=>name.trim().length <= 120 || '系列名称过长',
  })
  await change('set-series', video.id, value)
 } catch {}
}
async function refreshCollection(node: ResourceNode) {
 if (signal.aborted) return
 closeMenu()
 try {
  const {data} = await api.post(`/video-study/${encodeURIComponent(itemId(node))}/collection/refresh`, undefined, { signal })
  if (signal.aborted) return
  if (data.collection) { await load(); if (!signal.aborted) ElMessage.success(`已同步合集：${data.collection.name}`) }
  else ElMessage.info('B 站未返回该视频的合集')
 } catch { if (!signal.aborted) ElMessage.error('同步 B 站合集失败，请稍后重试') }
}
async function move(sources:ResourceNode[],target:ResourceNode|null) {
 if (target?.virtual) return
 for (const id of new Set(sources.filter(node => !node.virtual).map(itemId))) await change('move',id,'',target?.id ?? null)
 if (target) temporaryOpen.value.add(target.id)
}
function command(command:string,selection:ResourceNode[],target:ResourceNode|null) {
 if(command==='new-folder')void folder(parentOf(target))
 if(command==='rename'&&selection[0])void rename(selection[0])
 if(command==='delete')for(const node of selection.filter(n=>n.kind==='directory'&&!n.virtual&&n.id!==folderDraftId))void change('delete',node.id)
}
let timer:ReturnType<typeof setTimeout>|undefined, alive=true
const legacyTaskKey = 'codeyun.video-study.import'
const taskKey = `${legacyTaskKey}:${encodeURIComponent(props.ownerId ?? 'owner')}`
function readTask(key: string) {
 try { return localStorage.getItem(key) } catch { return null }
}
function keepTask(runId: string) {
 try {
  if (runId) localStorage.setItem(taskKey, runId)
  else localStorage.removeItem(taskKey)
 } catch { /* The current workspace can still poll. */ }
}
async function poll(runId:string, legacy = false) {
 if (!alive) return
 try {
  const {data}=await api.get(`/video-study/imports/${encodeURIComponent(runId)}`, { signal })
  if (!alive) return
  if (legacy) {
   // The import API confirms that the previous unscoped job belongs to this account.
   keepTask(runId)
   try { if (readTask(legacyTaskKey) === runId) localStorage.removeItem(legacyTaskKey) } catch {}
   legacy = false
  }
  importMessage.value=data.stage==='waiting-resource' ? '正在等待导入…' : data.message || '正在读取视频信息…'
  if(data.status==='succeeded') {
   keepTask('');importing.value=false;importMessage.value=''
   await load()
   if (alive && data.job_type === 'video_study_batch_import') {
    const {total, created, existing} = data.result
    ElMessage.success(total ? `新增 ${created} 个视频，跳过已导入的 ${existing} 个` : '这个范围内没有视频')
   }
   return
  }
  if(['failed','cancelled','interrupted'].includes(data.status)) {keepTask('');importing.value=false;error.value=data.error || data.message || '导入失败，请重试';return}
 } catch (error: any) {
  if (!alive) return
  if (error.response?.status === 404) {
   if (!legacy) keepTask('')
   importing.value = false
   importMessage.value = ''
   return
  }
  importMessage.value='连接中，稍后继续查询…'
 }
 if (alive) timer=setTimeout(()=>void poll(runId, legacy),2500)
}
async function add() {
 try {
  const {value}=await ElMessageBox.prompt('粘贴 B 站视频链接或 BV 号','新视频',{inputPlaceholder:'https://www.bilibili.com/video/BV…',confirmButtonText:'导入'})
  await submitImport('/video-study/imports',{url:value,parent:destination.value})
 }catch{}
}
async function submitImport(endpoint: string, payload: object) {
 if (!alive || importing.value) return
 importing.value=true;error.value='';importMessage.value='正在提交…'
 try {const {data}=await api.post(endpoint,payload);keepTask(data.id);void poll(data.id)}
 catch(e:any){
  if (!alive) return
  importing.value=false;importMessage.value=''
  const detail = e.response?.data?.detail
  error.value = typeof detail === 'string' ? detail : '提交失败，请稍后重试'
 }
}
function batchImport() {
 const scope = batchScope.value
 if (!scope) return
 closeMenu()
 void submitImport('/video-study/batch-imports',scope)
}
defineExpose({ add, importing, openSearch })
function closeMenu(){closeSubmenu();menu.value=undefined}
function key(event:KeyboardEvent){if(event.key==='Escape'){if(submenu.value)closeSubmenu(true);else closeMenu()}}
onMounted(() => {
 void load()
 void refreshProgress()
 document.addEventListener('pointerdown', closeMenu)
 document.addEventListener('keydown', key)
 window.addEventListener('resize', closeMenu)
 if (props.group === 'bilibili') {
  const owned = readTask(taskKey)
  const run = owned || readTask(legacyTaskKey)
  if (run) {
   importing.value = true
   void poll(run, !owned)
  }
 }
})
onBeforeUnmount(() => {
 alive = false
 requestScope.abort()
 clearTimeout(timer)
 clearTimeout(progressTimer)
 document.removeEventListener('pointerdown', closeMenu)
 document.removeEventListener('keydown', key)
 window.removeEventListener('resize', closeMenu)
})
</script>
<template>
 <section class="video-resources" @keydown.esc.capture="closeSearch">
  <div v-if="searchOpen" class="resource-filter"><input ref="searchInput" v-model="query" type="search" placeholder="搜索视频…" aria-label="搜索视频资源"></div>
  <p v-if="importing" role="status">{{ importMessage }}</p>
  <p v-if="error" role="alert">{{ error }} <button @click="load">重试加载</button></p>
  <div ref="resourceList" class="resource-list" v-context-menu="context" @scroll="closeMenu">
   <VueResourceExplorerHost :nodes="tree.nodes" :selected-id="selectedRowId" :compact-folders="false" :label="resourceLabels[group]" multi-select :can-drag="node=>!node.virtual&&node.id!==folderDraftId" :can-drop="(source,target)=>itemId(source)!==target?.id&&!source.virtual&&!target?.virtual&&target?.id!==folderDraftId" @open="openVideo" @selection="select" @toggle="toggleExpansion" @contextmenu="context" @move="move" @command="command">
    <template #file-icon="{node}">
     <img v-if="avatar(node)" class="uploader-avatar" :class="{'subtitle-unfinished':subtitleUnfinished(node)}" :src="avatar(node)!.face" :alt="avatar(node)!.name" referrerpolicy="no-referrer" loading="lazy" @error="avatarFailed">
     <svg v-else class="video-icon" :class="{'subtitle-unfinished':subtitleUnfinished(node)}" viewBox="0 0 20 20" aria-label="视频"><rect x="2" y="3" width="16" height="14" rx="2"/><path d="m8 7 5 3-5 3z"/></svg>
    </template>
    <template #label="{row}">
     <input v-if="row.id === folderDraftId && folderDraft" ref="folderDraftInput" v-model="folderDraft.name" class="folder-draft-input" type="text"
      aria-label="新建目录名称" placeholder="目录名称" :aria-invalid="!!folderDraft.error" :title="folderDraft.error || undefined" :readonly="folderDraft.saving"
      @input="folderDraft.error = ''" @click.stop @dblclick.stop @contextmenu.stop @keydown.stop="folderDraftKey" @blur="finishFolderDraft">
     <span v-else>
      <span :class="{'video-resource-name video-subtitle-title':row.node.kind==='file'}"
       :data-subtitle-stage="row.node.kind==='file' ? subtitleStage(row.node) : undefined"
       :title="row.node.kind==='file' ? `${row.label} · ${subtitleStageLabels[subtitleStage(row.node)]}` : undefined" @dblclick.stop="rename(row.node)">
       <img v-if="row.node.kind === 'directory' && avatar(row.node)" class="uploader-avatar directory-avatar" :src="avatar(row.node)!.face" alt="" referrerpolicy="no-referrer" loading="lazy" @error="avatarFailed">
       <template v-if="search"><template v-for="(part, index) in transcriptSearch([row.label], query)[0]" :key="index"><mark v-if="part.match" class="resource-search-match">{{ part.text }}</mark><template v-else>{{ part.text }}</template></template></template>
       <template v-else>{{ row.label }}</template>
      </span>
      <VideoDurationBar v-if="row.node.kind==='file'" :duration="durations.get(itemId(row.node)) ?? 0" :position="positions[itemId(row.node)]" />
     </span>
    </template>
   </VueResourceExplorerHost>
  </div>
  <footer>
   <template v-if="group==='chan' && progress">
    <div>字幕 {{ progress.completed }} / {{ progress.total }} · 时长 {{ progress.total_seconds ? (100*progress.processed_seconds/progress.total_seconds).toFixed(1) : 0 }}%<span v-if="progress.failed"> · {{ progress.failed }} 个异常/待重试</span></div>
    <div class="progress-folders">{{ progress.folders.map(f=>`${f.name} ${f.completed}/${f.total}`).join(' · ') }}</div>
    <div v-if="progress.current" class="progress-current" :title="progress.current.path">接续：{{ progress.current.path }}<br>{{ durationLabel(progress.current.offset) }} / {{ durationLabel(progress.current.duration) }}</div>
    <div class="progress-order">{{ progress.order }}；闲时自动补齐，每 20 秒更新</div>
   </template>
   <template v-else>{{ items.length }} 个视频</template>
   <div v-if="ocrProgress && ocrProgress.total" class="ocr-progress">
    画面字幕校对 {{ ocrProgress.checked }} / {{ ocrProgress.total }} · 自动校正 {{ ocrProgress.corrected }}<span v-if="ocrProgress.review_required"> · 待复核 {{ ocrProgress.review_required }}</span><span v-if="ocrProgress.failed || ocrProgress.retry"> · {{ ocrProgress.failed + ocrProgress.retry }} 个异常/待重试</span>
   </div>
   <div v-if="ocrProgress?.current" class="progress-current" :title="ocrProgress.current.path">画面接续：{{ ocrProgress.current.path }}<br>{{ ocrProgress.current.sampled_frames }} / {{ ocrProgress.current.total_frames }} 帧 · OCR {{ ocrProgress.current.ocr_frames }} 次</div>
  </footer>
  <Teleport to="body">
   <div v-if="menu" ref="menuElement" class="video-resource-menu" role="menu" :style="{left:menu.x+'px',top:menu.y+'px'}" @pointerdown.stop>
    <template v-if="menu.node?.kind==='file'">
     <button role="menuitem" @click="editSeries(menu!.node!)">自订系列…</button>
     <button v-if="group==='bilibili'" role="menuitem" @click="refreshCollection(menu!.node!)">同步 B 站合集</button>
    </template>
    <template v-else>
     <button v-if="!menu.node?.virtual" role="menuitem" @mouseenter="closeSubmenu()" @click="folder(menu!.scope.parent)">新建目录</button>
     <button v-if="batchScope" role="menuitem" :disabled="importing" @mouseenter="closeSubmenu()" @click="batchImport">批量导入</button>
     <button v-for="entry in submenuEntries" :key="entry.kind" class="submenu-trigger" role="menuitem" aria-haspopup="menu" :aria-expanded="submenu?.kind===entry.kind"
      @mouseenter="openSubmenu(entry.kind,$event)" @click="openSubmenu(entry.kind,$event,true)" @keydown.right.prevent="openSubmenu(entry.kind,$event,true)">
      {{ entry.label }}<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="m6 3 5 5-5 5" fill="none" stroke="currentColor" stroke-width="1.5" /></svg>
     </button>
     <div v-if="submenu" ref="submenuElement" class="video-resource-menu resource-submenu" role="menu" :aria-label="submenu.kind==='grouping'?'分组视图':'排序'" :style="submenu.position" @keydown="submenuKeys">
      <template v-if="submenu.kind==='grouping'">
       <button v-for="option in menuOptions" :key="option.id" role="menuitemradio" :aria-checked="viewAt(menu.scope.parent,menu.scope.path)===option.id" @click="setView(menu!.scope,option.id,menu!.node)">
        <span aria-hidden="true">{{ viewAt(menu.scope.parent,menu.scope.path)===option.id ? '✓' : '' }}</span>{{ option.label }}
       </button>
      </template>
      <template v-else>
       <button v-for="option in orderOptions" :key="option.id" role="menuitemradio" :aria-checked="orderAt(menu.scope.parent,menu.scope.path)===option.id" @click="setOrder(menu!.scope,option.id,menu!.node)">
        <span aria-hidden="true">{{ orderAt(menu.scope.parent,menu.scope.path)===option.id ? '✓' : '' }}</span>{{ option.label }}
       </button>
      </template>
     </div>
    </template>
   </div>
  </Teleport>
 </section>
</template>
<style scoped>
.uploader-avatar,.video-icon{width:16px;height:16px;flex:none}.uploader-avatar{border-radius:50%;object-fit:cover}.video-icon{fill:none;stroke:currentColor;stroke-width:1.4}
.directory-avatar{vertical-align:middle;margin-inline-end:4px;pointer-events:none}
.subtitle-unfinished{color:var(--reader-muted,var(--el-text-color-secondary))}.uploader-avatar.subtitle-unfinished{filter:grayscale(1)}
.resource-search-match{background:#ffe08a;color:#352900;border-radius:2px;box-decoration-break:clone;-webkit-box-decoration-break:clone}
.video-resources :deep(.resource-row:has(.resource-search-match)){height:auto;min-height:24px;padding-block:3px}
.video-resources :deep(.row-label:has(.resource-search-match)){white-space:normal;overflow-wrap:anywhere}
.video-resources :deep(.resource-row:has(.video-duration-bar)){height:auto;min-height:32px;padding-block:4px}
.video-resources :deep(.row-label:has(.video-duration-bar)){flex:1}
.video-resource-name{display:block;overflow:hidden;text-overflow:ellipsis}
.video-resources{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;font-size:12px}.resource-list{flex:1;min-height:0;overflow:auto}.resource-filter{display:flex;gap:4px;padding:7px 8px}.resource-filter input{min-width:0;flex:1;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:var(--reader-text)}button{border:0;background:none;color:var(--reader-link,#46746e);cursor:pointer;font:inherit;white-space:nowrap}footer,p{margin:0;padding:8px;color:var(--reader-muted)}footer{border-top:1px solid var(--reader-border)}.video-resource-menu{position:fixed;z-index:3000;width:max-content;padding:4px;border:1px solid #dce1e8;border-radius:5px;background:var(--reader-content,#fff);box-shadow:0 4px 16px #0002;font-size:13px}.video-resource-menu button{padding:6px 12px}.video-resource-menu button:hover{background:var(--reader-hover,#edf2fa)}
.progress-folders,.progress-order{font-size:11px;line-height:1.6;margin-top:4px}.progress-current{line-height:1.6;margin-top:5px;overflow-wrap:anywhere;color:var(--reader-text)}
.ocr-progress{font-size:11px;line-height:1.6;margin-top:4px}
.video-resource-menu button{display:flex;align-items:center;width:100%;text-align:left;color:var(--reader-text,#26364a);border-radius:3px}.video-resource-menu button:focus-visible{outline:2px solid var(--reader-link,#46746e);outline-offset:-2px}
.video-resource-menu button:disabled{opacity:.5;cursor:default}
.video-resource-menu .submenu-trigger{gap:8px;justify-content:space-between}.submenu-trigger[aria-expanded='true']{background:var(--reader-hover,#edf2fa)}
.resource-submenu{max-height:calc(100vh - 8px);box-sizing:border-box;overflow:auto}.resource-submenu button{gap:6px;padding:5px 8px}.resource-submenu button span{width:12px;color:var(--reader-link,#46746e)}
.video-resources :deep(.row-label:has(.folder-draft-input)){flex:1;overflow:visible}
.folder-draft-input{display:block;box-sizing:border-box;width:min(100%,220px);height:21px;padding:0 4px;border:1px solid var(--reader-border);border-radius:2px;background:var(--reader-content);color:var(--reader-text);font:inherit}
.folder-draft-input:focus{border-color:var(--reader-link,#46746e);outline:none}.folder-draft-input[aria-invalid='true']{border-color:var(--el-color-danger)}
</style>
