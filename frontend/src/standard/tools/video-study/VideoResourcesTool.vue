<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import api from '@/api'
import ResourceExplorer from '@/components/resource-explorer/ResourceExplorer.vue'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
const props = defineProps<{ selectedId: string; group: 'bilibili' | 'chan' }>()
const emit = defineEmits<{ open: [id: string] }>()
type Folder = { id: string; name: string; parent: string | null; path?: string }
type Video = { id: string; title: string; parent: string | null; owner?: { mid: number; name: string; face: string } }
const failedAvatars = ref(new Set<string>())
function owner(id: string) { return items.value.find(v => v.id === id)?.owner }
const items = ref<Video[]>([]), folders = ref<Folder[]>([]), expanded = ref(new Set<string>())
const query = ref(''), error = ref(''), loading = ref(false), importing = ref(false), importMessage = ref('')
type ChanProgress = {total:number;completed:number;failed:number;processed_seconds:number;total_seconds:number;order:string;current:{title:string;path:string;offset:number;duration:number}|null;folders:{name:string;completed:number;total:number}[]}
const progress = ref<ChanProgress>()
let progressTimer: ReturnType<typeof setTimeout> | undefined
function durationLabel(t:number) { return `${Math.floor(t/3600)}:${String(Math.floor(t/60)%60).padStart(2,'0')}:${String(Math.floor(t)%60).padStart(2,'0')}` }
async function refreshProgress() {
 if(props.group!=='chan'||!alive)return
 try {progress.value=(await api.get('/video-study/groups/chan/transcription-progress')).data} catch { /* Retain the last readable snapshot during restart. */ }
 if(alive)progressTimer=setTimeout(()=>void refreshProgress(),20000)
}
const destination = ref<string | null>(null)
const rootPath = ref('D:/data/m2311禅课合辑/视频')
function openFilesystem(parent: string | null) { const path=folders.value.find(f=>f.id===parent)?.path ?? rootPath.value; window.open('/cluster/view-chan-course?entry_id=30b82d72-8a76-4a74-be4b-4fc1591c6ce2&path='+encodeURIComponent(path), '_blank', 'noopener,noreferrer');menu.value=undefined }
const menu = ref<{ x: number; y: number; parent: string | null }>()
const nodes = computed<ResourceNode[]>(() => {
 const q = query.value.trim().toLowerCase()
 const build = (parent: string | null): ResourceNode[] => [
  ...folders.value.filter(f => f.parent === parent).map(f => ({ id:f.id, name:f.name, kind:'directory' as const, children:build(f.id), expanded:!!q || expanded.value.has(f.id), compact:false })),
  ...items.value.filter(v => v.parent === parent && (!q || `${v.title} ${v.id}`.toLowerCase().includes(q))).map(v => ({id:v.id,name:v.title,kind:'file' as const})),
 ]
 return build(null)
})
function accept(data: {items: Video[]; folders: Folder[]; root_path?: string}) { items.value=data.items; folders.value=data.folders; if(data.root_path)rootPath.value=data.root_path; let p=items.value.find(v=>v.id===props.selectedId)?.parent;while(p){expanded.value.add(p);p=folders.value.find(f=>f.id===p)?.parent} }
async function load() {
 loading.value=true; error.value=''
 try { accept((await api.get(`/video-study/groups/${props.group}`)).data) }
 catch { error.value='资源加载失败' }
 finally { loading.value=false }
}
async function change(action: string, item_id = '', name = '', parent: string | null = null) {
 try { accept((await api.post(`/video-study/groups/${props.group}`, {action,item_id,name,parent})).data); return true }
 catch(e:any) {error.value=e.response?.data?.detail || '操作失败';return false}
}
function parentOf(node: ResourceNode | null) { return !node ? null : node.kind === 'directory' ? node.id : items.value.find(v=>v.id===node.id)?.parent ?? null }
function select(nodes: ResourceNode[]) { destination.value=parentOf(nodes[0] ?? null) }
async function folder(parent: string | null) {
 menu.value=undefined
 try {const {value}=await ElMessageBox.prompt('目录名称','新建目录',{inputPlaceholder:'新建目录',inputValidator:v=>!!v?.trim() || '请输入名称'});if(await change('create','',value,parent)) {if(parent)expanded.value.add(parent)}} catch {}
}
async function rename(node:ResourceNode) {
 if(props.group==='chan'||node.kind!=='directory')return
 try {const {value}=await ElMessageBox.prompt('目录名称','重命名',{inputValue:node.name});await change('rename',node.id,value)}catch{}
}
function context(event:MouseEvent,node:ResourceNode|null=null) {
 event.preventDefault();event.stopPropagation()
 menu.value={x:Math.max(4,Math.min(event.clientX,innerWidth-140)),y:Math.max(4,Math.min(event.clientY,innerHeight-48)),parent:parentOf(node)}
}
async function move(sources:ResourceNode[],target:ResourceNode|null) {for(const source of sources)await change('move',source.id,'',target?.id??null);if(target)expanded.value.add(target.id)}
function command(command:string,selection:ResourceNode[],target:ResourceNode|null) {
 if(props.group==='chan')return
 if(command==='new-folder')void folder(parentOf(target))
 if(command==='rename'&&selection[0])void rename(selection[0])
 if(command==='delete')for(const node of selection.filter(n=>n.kind==='directory'))void change('delete',node.id)
}
let timer:ReturnType<typeof setTimeout>|undefined, alive=true
const taskKey='codeyun.video-study.import'
async function poll(runId:string) {
 if(!alive)return
 try {
  const {data}=await api.get(`/video-study/imports/${runId}`)
  importMessage.value=data.stage==='waiting-resource' ? '正在等待导入…' : data.message || '正在读取视频信息…'
  if(data.status==='succeeded') {localStorage.removeItem(taskKey);importing.value=false;importMessage.value='';await load();if(data.result?.id)emit('open',data.result.id);return}
  if(['failed','cancelled','interrupted'].includes(data.status)) {localStorage.removeItem(taskKey);importing.value=false;error.value=data.error || data.message || '导入失败，请重试';return}
 }catch {importMessage.value='连接中，稍后继续查询…'}
 timer=setTimeout(()=>void poll(runId),2500)
}
async function add() {
 try {
  const {value}=await ElMessageBox.prompt('粘贴 B 站视频链接或 BV 号','新视频',{inputPlaceholder:'https://www.bilibili.com/video/BV…',confirmButtonText:'导入'})
  importing.value=true;error.value='';importMessage.value='正在提交…'
  try {const {data}=await api.post('/video-study/imports',{url:value,parent:destination.value});localStorage.setItem(taskKey,data.id);void poll(data.id)}
  catch(e:any){importing.value=false;importMessage.value='';error.value=e.response?.data?.detail || '提交失败'}
 }catch{}
}
function closeMenu(){menu.value=undefined}
function key(event:KeyboardEvent){if(event.key==='Escape')closeMenu()}
onMounted(()=>{void load();void refreshProgress();document.addEventListener('pointerdown',closeMenu);document.addEventListener('keydown',key);window.addEventListener('resize',closeMenu);if(props.group==='bilibili'){const run=localStorage.getItem(taskKey);if(run){importing.value=true;void poll(run)}}})
onBeforeUnmount(()=>{alive=false;clearTimeout(timer);clearTimeout(progressTimer);document.removeEventListener('pointerdown',closeMenu);document.removeEventListener('keydown',key);window.removeEventListener('resize',closeMenu)})
</script>
<template>
 <section class="video-resources">
  <div class="resource-filter"><input v-model="query" type="search" placeholder="搜索视频…" aria-label="搜索视频资源"><button v-if="group==='bilibili'" :disabled="importing" @click="add">新视频</button><button title="刷新资源" aria-label="刷新资源" :disabled="loading" @click="load">↻</button></div>
  <p v-if="importing" role="status">{{ importMessage }}</p>
  <p v-if="error" role="alert">{{ error }} <button @click="load">刷新</button></p>
  <div class="resource-list" v-context-menu="context" @scroll="closeMenu">
   <ResourceExplorer :nodes="nodes" :selected-id="selectedId" :compact-folders="false" :label="group==='bilibili'?'B 站视频':'禅课视频'" multi-select :can-drag="()=>group==='bilibili'" :can-drop="(source,target)=>source.id!==target?.id" @open="emit('open',$event.id)" @selection="select" @toggle="(path,open)=>path.forEach(n=>open?expanded.add(n.id):expanded.delete(n.id))" @contextmenu="context" @move="move" @command="command">
    <template #file-icon="{node}">
     <img v-if="owner(node.id)?.face && !failedAvatars.has(node.id)" class="uploader-avatar" :src="owner(node.id)!.face" :alt="owner(node.id)!.name" :title="owner(node.id)!.name" referrerpolicy="no-referrer" loading="lazy" @error="failedAvatars.add(node.id)">
     <svg v-else class="video-icon" viewBox="0 0 20 20" aria-label="视频"><rect x="2" y="3" width="16" height="14" rx="2"/><path d="m8 7 5 3-5 3z"/></svg>
    </template>
    <template #label="{row}"><span @dblclick.stop="rename(row.node)">{{ row.label }}</span></template>
   </ResourceExplorer>
  </div>
  <footer>
   <template v-if="group==='chan' && progress">
    <div>字幕 {{ progress.completed }} / {{ progress.total }} · 时长 {{ progress.total_seconds ? (100*progress.processed_seconds/progress.total_seconds).toFixed(1) : 0 }}%<span v-if="progress.failed"> · {{ progress.failed }} 个异常/待重试</span></div>
    <div class="progress-folders">{{ progress.folders.map(f=>`${f.name} ${f.completed}/${f.total}`).join(' · ') }}</div>
    <div v-if="progress.current" class="progress-current" :title="progress.current.path">接续：{{ progress.current.path }}<br>{{ durationLabel(progress.current.offset) }} / {{ durationLabel(progress.current.duration) }}</div>
    <div class="progress-order">{{ progress.order }}；闲时自动补齐，每 20 秒更新</div>
   </template>
   <template v-else>{{ items.length }} 个视频</template>
  </footer>
  <Teleport to="body"><div v-if="menu" class="video-resource-menu" role="menu" :style="{left:menu.x+'px',top:menu.y+'px'}" @pointerdown.stop><button v-if="group==='bilibili'" role="menuitem" @click="folder(menu!.parent)">新建目录</button><button v-else role="menuitem" @click="openFilesystem(menu!.parent)">在文件浏览器中打开</button></div></Teleport>
 </section>
</template>
<style scoped>
.uploader-avatar,.video-icon{width:16px;height:16px;flex:none}.uploader-avatar{border-radius:50%;object-fit:cover}.video-icon{fill:none;stroke:currentColor;stroke-width:1.4}
.video-resources{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;font-size:12px}.resource-list{flex:1;min-height:0;overflow:auto}.resource-filter{display:flex;gap:4px;padding:7px 8px}.resource-filter input{min-width:0;flex:1;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:var(--reader-text)}button{border:0;background:none;color:var(--reader-link,#46746e);cursor:pointer;font:inherit;white-space:nowrap}footer,p{margin:0;padding:8px;color:var(--reader-muted)}footer{border-top:1px solid var(--reader-border)}.video-resource-menu{position:fixed;z-index:3000;width:max-content;padding:4px;border:1px solid #dce1e8;border-radius:5px;background:var(--reader-content,#fff);box-shadow:0 4px 16px #0002;font-size:13px}.video-resource-menu button{padding:6px 12px}.video-resource-menu button:hover{background:var(--reader-hover,#edf2fa)}
.progress-folders,.progress-order{font-size:11px;line-height:1.6;margin-top:4px}.progress-current{line-height:1.6;margin-top:5px;overflow-wrap:anywhere;color:var(--reader-text)}
</style>
