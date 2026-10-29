<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { foldNewGroups, renameCommand, type GallerySnapshot, type GalleryCommand, type GalleryPreview, type GalleryCanvasDrag } from './gallery'

const props = defineProps<{ state: GallerySnapshot | null; scope: string; disabled: boolean }>()
const emit = defineEmits<{ command: [command: GalleryCommand]; itemDrag: [value: { documentId: string; itemId: string } | null] }>()
const query = ref(''), searchOpen = ref(false), newGroup = ref(''), creating = ref(false), over = ref('')
// The gallery state arrives after mount: fold each group the first time it is seen.
const collapsed = ref(new Set<string>()), seenGroups = new Set<string>()
watch(() => props.state?.groups, groups => foldNewGroups(collapsed.value, seenGroups, groups ?? []), { immediate: true })
const menu = ref('')
/**
 * With a canvas selection the group row is the store button: one click stores it there
 * (the folded state is kept; the count changing is the feedback). Without one it folds.
 * Rename by double-click only without a selection, and clicks right after a store are
 * swallowed so a double-click never stores, then folds or renames.
 */
const selected = computed(() => locked.value ? 0 : props.state?.selection.ids.length ?? 0)
let storedAt = 0
function toggle(groupId: string) { collapsed.value.has(groupId) ? collapsed.value.delete(groupId) : collapsed.value.add(groupId) }
function clickGroup(groupId: string) {
  if (Date.now() - storedAt < 500) return
  if (!selected.value) return toggle(groupId)
  storedAt = Date.now()
  emit('command', { action: 'store', groupId, selectedIds: props.state!.selection.ids })
}
function dblclickGroup(group: { id: string; title: string }) {
  if (!locked.value && !selected.value && Date.now() - storedAt >= 500) edit('group', group.id, group.title)
}
/** Direct manipulation only: drag items/groups, double-click to rename, Delete removes an empty group. */
const notice = ref<Record<string, string>>({})
function removeGroup(groupId: string) {
  if (locked.value || editing.value) return
  if (count(groupId) > 0) {
    notice.value = { ...notice.value, [groupId]: '先移走子图' }
    setTimeout(() => { const { [groupId]: _, ...rest } = notice.value; notice.value = rest }, 1600)
    return
  }
  emit('command', { action: 'delete-group', groupId })
}
function dragGroup(event: DragEvent, groupId: string) {
  if (locked.value) { event.preventDefault(); return }
  event.dataTransfer!.effectAllowed = 'move'
  event.dataTransfer!.setData('application/x-codeyun-gallery-group', JSON.stringify({ scope: props.scope, groupId }))
}
const editing = ref<{ kind: 'group' | 'item'; id: string; title: string; original: string }>()
const root = ref<HTMLElement>()
const locked = computed(() => props.disabled || !props.state || props.state.readOnly)
watch(locked, value => { if (value) { menu.value = ''; editing.value = undefined; creating.value = false } })
const count = (groupId: string) => props.state?.items.filter(item => item.groupId === groupId).length ?? 0
const items = (groupId: string) => props.state?.items.filter(item => item.groupId === groupId && item.title.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())) ?? []
const expanded = (id: string) => !!query.value.trim() || !collapsed.value.has(id)
watch(() => props.scope, () => { query.value = ''; searchOpen.value = false; creating.value = false; editing.value = undefined; menu.value = ''; collapsed.value = new Set(); seenGroups.clear(); foldNewGroups(collapsed.value, seenGroups, props.state?.groups ?? []) })
function toggleSearch() { searchOpen.value = !searchOpen.value; if (!searchOpen.value) query.value = '' }
function toggleCreate() { if (!locked.value) { creating.value = !creating.value; newGroup.value = ''; menu.value = '' } }
/** Explicit rows choose their group; blank space and the tool heading use the
 * first group. The workspace validates the source canvas before forwarding. */
function canvasDrag(value: GalleryCanvasDrag) {
  over.value = ''
  if (locked.value || value.phase === 'cancel' || !root.value) return
  const target = document.elementFromPoint(value.x, value.y)
  const tool = root.value.closest('[data-dock-tool="gallery"]')
  if (!target || !(root.value.contains(target) || (tool && tool.contains(target)))) return
  const id = target.closest<HTMLElement>('[data-gallery-group]')?.dataset.galleryGroup ?? props.state?.groups[0]?.id
  const group = props.state?.groups.find(item => item.id === id)
  if (!group) return
  if (value.phase === 'end') store(group.id, value.ids)
  else over.value = group.id
  return group.title
}
defineExpose({ toggleSearch, toggleCreate, locked, searchOpen, creating, canvasDrag })
function create() {
  if (locked.value || !newGroup.value.trim()) return
  emit('command', { action: 'create-group', title: newGroup.value.trim() }); newGroup.value = ''; creating.value = false
}
/** Enter and blur both commit; Esc clears editing first, so its trailing blur commits nothing. */
function rename() {
  const edit = editing.value
  if (!edit) return
  editing.value = undefined
  const command = locked.value ? null : renameCommand(edit)
  if (command) emit('command', command)
}
function edit(kind: 'group' | 'item', id: string, title: string) { editing.value = { kind, id, title, original: title }; menu.value = '' }
function store(groupId: string, ids = props.state?.selection.ids ?? []) {
  if (!locked.value && ids.length) { emit('command', { action: 'store', groupId, selectedIds: ids }); collapsed.value.delete(groupId) }
}
function dragItem(event: DragEvent, itemId: string) {
  menu.value = ''
  if (locked.value) { event.preventDefault(); return }
  event.dataTransfer!.effectAllowed = 'move'
  event.dataTransfer!.setData('application/x-codeyun-gallery-item', JSON.stringify({ documentId: props.scope, itemId }))
  emit('itemDrag', { documentId: props.scope, itemId })
}
function dragOver(event: DragEvent, groupId: string) {
  if (locked.value || !event.dataTransfer?.types.some(type => ['application/x-codeyun-gallery-item', 'application/x-codeyun-gallery-group'].includes(type))) return
  event.preventDefault(); event.dataTransfer.dropEffect = 'move'; over.value = groupId
}
function drop(event: DragEvent, groupId: string) {
  over.value = ''
  if (locked.value) return
  event.preventDefault()
  try {
    const moved = event.dataTransfer?.getData('application/x-codeyun-gallery-group')
    if (moved) { const value = JSON.parse(moved); if (value.scope === props.scope && value.groupId !== groupId) emit('command', { action: 'place-group', groupId: value.groupId, beforeId: groupId }); return }
    const raw = event.dataTransfer?.getData('application/x-codeyun-gallery-item')
    if (raw) { const value = JSON.parse(raw); if (value.documentId === props.scope && typeof value.itemId === 'string') { emit('command', { action: 'move', itemId: value.itemId, groupId }); collapsed.value.delete(groupId) } }
  } catch { /* Ignore foreign drag payloads. */ }
}
function edgePath(preview: GalleryPreview, edge: GalleryPreview['edges'][number]) {
  const source = preview.nodes.find(node => node.id === edge.source), target = preview.nodes.find(node => node.id === edge.target)
  if (!source || !target) return ''
  const x = source.x + source.width / 2, y = source.y + source.height / 2
  const tx = target.x + target.width / 2, ty = target.y + target.height / 2
  return `M${x},${y} H${(x + tx) / 2} V${ty} H${tx}`
}
</script>

<template>
  <section ref="root" class="gallery-tool" aria-label="图库内容" @keydown.esc="menu = ''; editing = undefined; creating = false" @focusout="event => { if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node)) menu = '' }">
    <div v-if="searchOpen" class="search"><svg viewBox="0 0 24 24"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg><input v-model="query" autofocus type="search" placeholder="搜索子图" aria-label="搜索图库子图"></div>
    <form v-if="creating" class="inline-form" @submit.prevent="create"><input v-model="newGroup" autofocus maxlength="120" placeholder="分组名称" aria-label="新分组名称" :disabled="locked"><button :disabled="locked || !newGroup.trim()" aria-label="添加分组">✓</button><button type="button" aria-label="取消添加分组" @click="creating = false">×</button></form>
    <p v-if="!state" class="empty">{{ scope ? '正在加载…' : '打开画布后查看图库' }}</p>
    <p v-else-if="state.readOnly" class="readonly">只读</p>
    <div class="groups">
      <section v-for="group in state?.groups ?? []" :key="group.id" class="group" :class="{ over: over === group.id }" :data-gallery-group="group.id" @dragover="dragOver($event, group.id)" @dragleave="event => { if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node)) over = '' }" @drop="drop($event, group.id)">
        <div class="group-heading" :class="{ storing: selected && editing?.id !== group.id }" :draggable="!locked && editing?.id !== group.id" @dragstart="dragGroup($event, group.id)">
          <button class="fold" :aria-label="`${expanded(group.id) ? '折叠' : '展开'}${group.title}`" :aria-expanded="expanded(group.id)" @click="toggle(group.id)"><svg viewBox="0 0 16 16" class="chevron" :class="{ expanded: expanded(group.id) }"><path d="m6 4 4 4-4 4"/></svg></button><button class="group-title" :aria-label="selected ? `收纳选中到${group.title}` : undefined" :aria-expanded="selected ? undefined : expanded(group.id)" :title="notice[group.id] || undefined" @click="clickGroup(group.id)" @dblclick.prevent="dblclickGroup(group)" @keydown.delete.prevent="removeGroup(group.id)" @keydown.backspace.prevent="removeGroup(group.id)"><input v-if="editing?.kind === 'group' && editing.id === group.id" v-model="editing.title" class="inline-name" autofocus maxlength="120" aria-label="分组名称" @click.stop @dblclick.stop @keydown.enter.prevent="rename" @keydown.esc.stop.prevent="editing = undefined" @keydown.delete.stop @keydown.backspace.stop @blur="rename"><span v-else>{{ group.title }}</span><small v-if="notice[group.id]" class="notice" role="status">{{ notice[group.id] }}</small><small v-if="selected && editing?.id !== group.id" class="store-hint" aria-hidden="true">+{{ selected }}</small><small class="count">{{ count(group.id) }}</small></button>
        </div>
        <template v-if="expanded(group.id)">
          <article v-for="item in items(group.id)" :key="item.id" class="item" :class="{ 'menu-open': menu === item.id }" :data-gallery-item="item.id" :draggable="!locked" @dragstart.stop="dragItem($event, item.id)" @dragend="emit('itemDrag', null)">
            <div class="item-row">
              <div class="thumbnail" aria-hidden="true"><svg v-if="item.preview?.nodes.length" viewBox="0 0 96 62"><path v-for="(edge, index) in item.preview.edges" :key="index" :d="edgePath(item.preview, edge)" class="preview-edge"/><rect v-for="node in item.preview.nodes" :key="node.id" :x="node.x" :y="node.y" :width="node.width" :height="node.height" rx="1.5" class="preview-node"/></svg><svg v-else viewBox="0 0 24 24" class="fallback"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 9h8M8 13h5"/></svg></div>
              <div class="item-copy"><input v-if="editing?.kind === 'item' && editing.id === item.id" v-model="editing.title" class="inline-name" autofocus maxlength="120" aria-label="子图名称" draggable="false" @keydown.enter.prevent="rename" @keydown.esc.stop.prevent="editing = undefined" @blur="rename"><div v-else class="item-title" :title="item.title" @dblclick="!locked && edit('item', item.id, item.title)">{{ item.title }}</div></div>
              <div v-if="!locked" class="item-actions hover-action"><button class="icon take" :aria-label="`取回画布：${item.title}`" title="取回画布" @click="emit('command', { action: 'take', itemId: item.id }); menu = ''"><svg viewBox="0 0 24 24"><path d="m8 5-4 4 4 4M4 9h10a5 5 0 0 1 0 10h-3"/></svg></button></div>
            </div>
          </article>
          <p v-if="query.trim() && !items(group.id).length" class="empty search-empty">没有匹配的子图</p>
        </template>
      </section>
      <p v-if="state && !state.groups.length" class="empty">点击 + 添加分组</p>
    </div>
  </section>
</template>

<style scoped>
.gallery-tool{display:flex;flex-direction:column;min-height:0;height:100%;box-sizing:border-box;color:var(--reader-text);font-size:12px;position:relative}
button,input{font:inherit;color:inherit;box-sizing:border-box;min-width:0}button{cursor:pointer;border:0;background:transparent}button:disabled{opacity:.4;cursor:default}button:focus-visible,input:focus-visible{outline:2px solid var(--reader-active-text,#609ef8);outline-offset:-2px}svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round;flex:none}small,.empty,.readonly{color:var(--reader-muted)}p{margin:0}.empty{padding:14px 12px;font-size:11px}.readonly{padding:6px 12px;font-size:10px}
.search,.inline-form{display:flex;align-items:center;gap:6px;margin:8px 10px;padding:5px 7px;background:var(--reader-content);border:1px solid var(--reader-border);border-radius:6px}.search svg{width:14px;height:14px;color:var(--reader-muted)}input{flex:1;width:0;background:transparent;border:0;padding:3px;outline:none}.inline-form button{padding:2px 4px}.groups{flex:1;overflow:auto;min-height:0;padding:2px 0}.group{border-bottom:1px solid var(--reader-border);position:relative}.group.over{background:var(--reader-hover);box-shadow:inset 3px 0 var(--reader-active-text,#609ef8)}.group-heading{display:flex;align-items:center;gap:4px;padding:0 10px;min-height:42px;border-radius:6px;margin:0 4px}.fold{display:flex;align-items:center;justify-content:center;padding:6px 4px;margin-left:-4px;border-radius:3px}.fold:hover{background:var(--reader-hover)}.group-heading.storing{cursor:copy}.group-heading.storing .group-title{cursor:copy}.group-heading.storing:hover{background:var(--reader-hover)}.store-hint{margin-left:auto;font-size:10px;font-weight:400;color:var(--reader-active-text,#609ef8);opacity:.45}.group-heading.storing:hover .store-hint{opacity:1}.group-title{display:flex;align-items:center;gap:8px;flex:1;min-width:0;text-align:left;font-weight:600;padding:10px 0}.group-title span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.chevron{width:12px;height:12px;color:var(--reader-muted);transition:transform .15s}.chevron.expanded{transform:rotate(90deg)}.count{font-size:10px;font-weight:400;background:var(--reader-hover);border-radius:4px;padding:2px 5px;line-height:1.2}.icon{display:flex;justify-content:center;align-items:center;width:26px;height:26px;flex:none;border-radius:4px;font-size:16px}.icon:hover,.menu button:hover,.hover-action{opacity:0;pointer-events:none}.group-heading:hover .hover-action,.group-heading:focus-within .hover-action,.hover-action.visible,.item:hover .hover-action,.item:focus-within .hover-action,.item.menu-open .hover-action{opacity:1;pointer-events:auto}
.item{margin:0 7px;border-radius:6px;cursor:grab}.item-row{display:flex;align-items:center;gap:9px;padding:6px 5px;border-top:1px solid var(--reader-border)}.item:hover,.item:focus-within,.item.menu-open{background:var(--reader-hover)}.thumbnail{width:70px;height:46px;flex:none;background:var(--reader-content);border:1px solid var(--reader-border);border-radius:4px;display:flex;align-items:center;justify-content:center;overflow:hidden}.thumbnail>svg{width:100%;height:100%}.thumbnail>svg.fallback{width:22px;height:22px;color:var(--reader-muted)}.preview-edge{stroke:var(--reader-muted);stroke-width:1;vector-effect:non-scaling-stroke}.preview-node{fill:var(--reader-hover);stroke:var(--reader-active-text,#609ef8);stroke-width:.8;vector-effect:non-scaling-stroke}.item-copy{flex:1;min-width:0}.item-title{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;line-height:1.6;font-weight:500}.item-actions{display:flex;flex:none;gap:1px}.take{color:var(--reader-active-text,#609ef8)}.menu{display:flex;flex-direction:column;width:max-content;max-width:calc(100% - 20px);border:1px solid var(--reader-border);background:var(--reader-content);border-radius:5px;margin:0 10px 8px;padding:3px}.menu button{text-align:left;padding:7px 9px;border-radius:3px;font-size:11px}.inline-name{flex:1;width:100%;box-sizing:border-box;min-width:0;padding:2px 4px;border:1px solid var(--reader-border);border-radius:3px;background:var(--reader-content);color:inherit;font:inherit}.notice{font-size:10px;color:var(--reader-muted)}.group-heading[draggable=true]{cursor:grab}.search-empty{padding:4px 12px 10px}
@media(hover:none){.hover-action{opacity:1;pointer-events:auto}}
</style>

