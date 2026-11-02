<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

/** Graph todos ("接力"): ordered by next check; a row locates its node (cmd/middle
 * click opens it in a new tab). Status and next time are edited in place. */
type Todo = { status: keyof typeof STATUS_LABELS | 'paused'; device: string | null; nextTime: string | null; window: unknown; priority: number }
type Row = { id: string; title: string; todo: Todo; todoLog?: string[] }
const props = defineProps<{ graphId: string; request: (path: string, method?: string, body?: unknown) => Promise<any>; href: (nodeId: string) => string }>()
const emit = defineEmits<{ locate: [nodeId: string] }>()
const STATUS_LABELS = { todo: '待办', doing: '进行中', shelved: '搁置', merged: '并入', dropped: '不做', done: '完成' } as const
const CLOSED = new Set(['merged', 'dropped', 'done'])
const showClosed = ref(false)
const editing = ref('')
const rows = ref<Row[]>([]), edges = ref<{ source: string; target: string; label: string }[]>([]), error = ref('')

async function load() {
  if (!props.graphId) return
  try {
    const [list, graph] = await Promise.all([props.request('/nodes?todo=1&limit=1000'), props.request('/graph')])
    rows.value = list.items
    edges.value = graph.edges ?? []
    const logs = new Map((graph.nodes ?? []).map((n: any) => [n.id, n.todoLog]))
    rows.value = rows.value.map(row => ({ ...row, todoLog: (logs.get(row.id) as string[] | undefined) ?? row.todoLog }))
    error.value = ''
  } catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
}
watch(() => props.graphId, load, { immediate: true })
// Background tabs skip the refresh and catch up once visible again.
const refresh = () => { if (document.visibilityState === 'visible') void load() }
const timer = setInterval(refresh, 60_000)
document.addEventListener('visibilitychange', refresh)
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener('visibilitychange', refresh) })

const byId = computed(() => new Map(rows.value.map(row => [row.id, row])))
const sorted = computed(() => [...rows.value].filter(row => showClosed.value || !CLOSED.has(row.todo.status)).sort((a, b) =>
  (a.todo.nextTime ?? '9999').localeCompare(b.todo.nextTime ?? '9999') || b.todo.priority - a.todo.priority))
function blockers(row: Row) {
  return edges.value.filter(edge => edge.target === row.id && edge.label.trim() === '前置')
    .map(edge => byId.value.get(edge.source)).filter(source => source && source.todo.status !== 'done').map(source => source!.title)
}
function when(value: string | null) {
  if (!value) return ''
  const date = new Date(value), now = new Date(), pad = (n: number) => String(n).padStart(2, '0')
  const clock = `${pad(date.getHours())}:${pad(date.getMinutes())}`
  if (date.toDateString() === now.toDateString()) return clock
  const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${clock}`
  return date.getFullYear() === now.getFullYear() ? day : `${date.getFullYear()}/${day}`
}
function localInput(value: string | null) {
  if (!value) return ''
  const date = new Date(value), pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
function isoWithOffset(local: string) {
  const date = new Date(local), offset = -date.getTimezoneOffset(), sign = offset >= 0 ? '+' : '-', pad = (n: number) => String(Math.abs(n)).padStart(2, '0')
  return `${local}:00${sign}${pad(Math.trunc(offset / 60))}:${pad(offset % 60)}`
}
async function patch(row: Row, todo: Partial<Todo>) {
  try { await props.request(`/nodes/${encodeURIComponent(row.id)}`, 'PATCH', { todo }); await load() }
  catch (reason) { error.value = reason instanceof Error ? reason.message : String(reason) }
}
function open(event: MouseEvent, row: Row) {
  if (event.metaKey || event.ctrlKey || event.button === 1) return  // The browser opens the link in a new tab.
  event.preventDefault(); emit('locate', row.id)
}
defineExpose({ load })
</script>
<template>
  <div class="todo-panel">
    <p v-if="error" class="todo-error" role="alert">{{ error }}</p>
    <button v-if="rows.some(row => CLOSED.has(row.todo.status))" type="button" class="todo-closed" :aria-pressed="showClosed" :title="showClosed ? '隐藏并入/不做/完成' : '显示并入/不做/完成'" @click="showClosed = !showClosed">{{ showClosed ? '−' : '+' }} {{ rows.filter(row => CLOSED.has(row.todo.status)).length }}</button>
    <div v-for="row in sorted" :key="row.id" class="todo-row" :title="(row.todoLog ?? []).slice(-5).join('\n')">
      <span class="todo-dot" :data-status="row.todo.status" />
      <a class="todo-title" :href="href(row.id)" @click="open($event, row)">{{ row.title || row.id.slice(0, 8) }}</a>
      <span class="todo-device">{{ row.todo.device ?? '' }}</span>
      <select class="todo-status" :value="row.todo.status" aria-label="状态" @change="patch(row, { status: ($event.target as HTMLSelectElement).value as Todo['status'] })">
        <option v-for="(label, value) in STATUS_LABELS" :key="value" :value="value">{{ label }}</option>
      </select>
      <input v-if="editing === row.id" class="todo-time" type="datetime-local" :value="localInput(row.todo.nextTime)" aria-label="下次检查"
        autofocus @blur="editing = ''"
        @change="editing = ''; patch(row, { nextTime: ($event.target as HTMLInputElement).value ? isoWithOffset(($event.target as HTMLInputElement).value) : null })" />
      <button v-else type="button" class="todo-when" :title="row.todo.nextTime ?? ''" aria-label="下次检查" @click="editing = row.id">{{ when(row.todo.nextTime) }}</button>
      <small v-if="row.todo.status === 'todo' && blockers(row).length" class="todo-blocked">← {{ blockers(row).join('、') }}</small>
    </div>
  </div>
</template>
<style scoped>
.todo-panel{display:flex;flex-direction:column;gap:2px;padding:4px;font-size:12px;overflow:auto;min-height:0}
.todo-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:3px 4px;border-radius:4px}
.todo-row:hover{background:var(--reader-hover)}
.todo-dot{width:8px;height:8px;border-radius:50%;flex:0 0 8px;background:#9ca3af}
.todo-closed{align-self:flex-end;border:0;background:transparent;color:var(--reader-muted);font:inherit;font-size:11px;cursor:pointer}
.todo-dot[data-status="todo"]{background:#f59e0b}.todo-dot[data-status="doing"]{background:#3b82f6}.todo-dot[data-status="done"]{background:#22c55e}
.todo-title{flex:1 1 40%;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:inherit;text-decoration:none}
.todo-title:hover{text-decoration:underline}
.todo-device{color:var(--reader-muted)}
.todo-status,.todo-time{font:inherit;font-size:11px;background:transparent;color:inherit;border:1px solid var(--border, #555);border-radius:3px}
.todo-time{width:150px}
.todo-when{min-width:44px;min-height:16px;padding:0 2px;border:0;background:transparent;color:var(--reader-muted);font:inherit;font-size:11px;cursor:pointer;text-align:left}
.todo-when:hover{background:var(--reader-hover);color:inherit}
.todo-blocked{width:100%;padding-left:14px;color:var(--reader-muted)}
.todo-error{color:#ef4444}
</style>
