<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import SheetGrid, { type SheetRow } from '@/research/components/sheet/SheetGrid.vue'

/** 榜单页「题目」区：基准的全部公开题，按分类（?group=）筛、搜索，表格里点题目进单题（?task=），单题页只显示中文，原题和原始配置收在「原文」里。
 * 数据见 computer_use_boards.py 的 /benchmarks/<基准>/tasks。 */
interface TaskBrief { id: string; group: string; title?: string; instruction_zh?: string; extra?: Record<string, string> }
interface TaskFull extends TaskBrief { instruction: string; setup?: string; check?: string; context?: string; source?: string; image?: string }
const props = defineProps<{ bench: string; href: string }>()
const API = '/paper-research/computer-use/benchmarks'

const route = useRoute()
const list = ref<{ groups: Record<string, string>; note: string; tasks: TaskBrief[] } | null>(null)
const error = ref('')
const q = ref('')
watch(() => props.bench, async b => {
  list.value = null; error.value = ''; q.value = ''
  try { list.value = (await http.get(`${API}/${b}/tasks`)).data } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })

const group = computed(() => String(route.query.group ?? ''))
const taskId = computed(() => String(route.query.task ?? ''))
const linkTo = (query: Record<string, string>) => ({ path: props.href, query })
const counts = computed(() => {
  const n: Record<string, number> = {}
  for (const t of list.value?.tasks ?? []) n[t.group] = (n[t.group] ?? 0) + 1
  return Object.entries(list.value?.groups ?? {}).filter(([k]) => n[k]).map(([key, name]) => ({ key, name, n: n[key]! }))
})
const shown = computed(() => {
  const kw = q.value.trim().toLowerCase()
  return (list.value?.tasks ?? []).filter(t => (!group.value || t.group === group.value)
    && (!kw || [t.id, t.title, t.instruction_zh, ...Object.values(t.extra ?? {})].some(s => String(s ?? '').toLowerCase().includes(kw))))
})
// 与分类名完全相同（如「网站」）或全表只有一种取值（如子集全是 dev）的字段不另占一列，单题页仍显示
const extraKeys = computed(() => {
  const tasks = list.value?.tasks ?? []
  return [...new Set(tasks.flatMap(t => Object.keys(t.extra ?? {})))]
    .filter(k => !tasks.every(t => !t.extra?.[k] || t.extra[k] === list.value?.groups[t.group]))
    .filter(k => tasks.length < 2 || new Set(tasks.map(t => t.extra?.[k] ?? '')).size > 1)
})
const columns = computed(() => ['题目', ...(group.value ? [] : ['分类']), ...extraKeys.value, '题面'])
const rows = computed<SheetRow[]>(() => shown.value.map(t => {
  const qs = new URLSearchParams({ ...(group.value ? { group: group.value } : {}), task: t.id }).toString()
  return {
    题目: `[${t.title || t.id}](${props.href}?${qs})`, 分类: list.value?.groups[t.group] ?? t.group, 题面: t.instruction_zh ?? '',
    ...Object.fromEntries(extraKeys.value.map(k => [k, t.extra?.[k] ?? ''])),
  }
}))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)

const task = ref<TaskFull | null>(null)
watch([() => props.bench, taskId], async ([b, id]) => {
  task.value = null
  if (!id) return
  try { task.value = (await http.get(`${API}/${b}/tasks/${encodeURIComponent(id)}`)).data } catch (e) { error.value = errorMessage(e) }
}, { immediate: true })
const backQuery = computed((): Record<string, string> => (group.value ? { group: String(group.value) } : {}))
</script>

<template>
  <section class="tasks">
    <div v-if="error" class="status" role="status">{{ error }}</div>
    <template v-else-if="taskId">
      <RouterLink class="back" :to="linkTo(backQuery)">← 全部题目</RouterLink>
      <article v-if="task" class="card">
        <div class="head">
          <b>{{ task.title || task.id }}</b>
          <span class="tag">{{ list?.groups[task.group] ?? task.group }}</span>
          <template v-for="(v, k) in task.extra" :key="k"><span v-if="v !== list?.groups[task.group]" class="tag">{{ k }}：{{ v }}</span></template>
        </div>
        <p class="ins">{{ task.instruction_zh || task.instruction }}</p>
        <dl class="kv">
          <template v-if="task.setup"><dt>开局</dt><dd>{{ task.setup }}</dd></template>
          <template v-if="task.check"><dt>判分</dt><dd>{{ task.check }}</dd></template>
        </dl>
        <img v-if="task.image" :src="task.image" class="shot" alt="题目截图" loading="lazy">
        <details class="orig">
          <summary>原文</summary>
          <p class="id">题号 {{ task.id }}<a v-if="task.source" :href="task.source" target="_blank" rel="noopener">官方原件</a></p>
          <p class="en">{{ task.instruction }}</p>
          <pre v-if="task.context">{{ task.context }}</pre>
        </details>
      </article>
    </template>
    <template v-else-if="list">
      <h3 class="sec">题目<small v-if="list.tasks.length">{{ list.tasks.length }} 道</small></h3>
      <p v-if="list.note" class="note">{{ list.note }}</p>
      <nav v-if="counts.length > 1" class="chips">
        <RouterLink :to="linkTo({})" :class="{ on: !group }">全部 {{ list.tasks.length }}</RouterLink>
        <RouterLink v-for="g in counts" :key="g.key" :to="linkTo({ group: g.key })" :class="{ on: group === g.key }">{{ g.name }} {{ g.n }}</RouterLink>
      </nav>
      <template v-if="list.tasks.length">
      <div class="bar">
        <input v-model="q" type="search" placeholder="搜索题目" aria-label="搜索题目">
        <span v-if="q" class="hit">{{ shown.length }} 道</span>
        <button type="button" class="btn" @click="grid?.downloadXlsx(`${bench}-题目.xlsx`, bench.slice(0, 30))">下载 xlsx</button>
      </div>
      <SheetGrid ref="grid" :model-value="rows" :columns="columns" :link-columns="{ 题目: '' }" read-only :min-rows="0" />
      </template>
    </template>
  </section>
</template>

<style scoped>
.tasks { margin-bottom: 16px; }
.sec { margin: 0 0 6px; font-size: 15px; }
.sec small { margin-left: 6px; font-weight: 400; color: #8a97a8; font-size: 12px; }
.note { margin: 0 0 6px; font-size: 13px; color: #6b7280; }
.chips { display: flex; flex-wrap: wrap; gap: 4px 6px; margin-bottom: 6px; }
.chips a { padding: 1px 8px; border: 1px solid #e5e7eb; border-radius: 10px; font-size: 13px; color: #374151; text-decoration: none; }
.chips a.on { border-color: #93b4f5; background: #e8f0fe; color: #1d4ed8; }
.bar { display: flex; align-items: center; gap: 10px; margin-bottom: 6px; }
.bar input { width: 220px; padding: 3px 8px; border: 1px solid #d1d5db; border-radius: 4px; font-size: 13px; }
.hit { font-size: 13px; color: #6b7280; }
.btn { padding: 3px 10px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; font-size: 13px; cursor: pointer; }
.back { display: inline-block; margin-bottom: 6px; font-size: 13px; color: #2563eb; }
.card { padding: 10px 12px; border: 1px solid #e5e7eb; border-radius: 6px; background: #fff; }
.head { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 8px; font-size: 15px; }
.tag { padding: 0 6px; border-radius: 3px; background: #f1f5f9; color: #475569; font-size: 12px; }
.ins { margin: 8px 0; font-size: 14px; line-height: 1.65; white-space: pre-wrap; }
.kv { display: grid; grid-template-columns: max-content minmax(0, 1fr); gap: 6px 12px; margin: 0 0 8px; font-size: 14px; line-height: 1.55; }
.kv dt { color: #6b7280; }
.kv dd { margin: 0; }
.shot { display: block; max-width: 100%; margin: 4px 0 8px; border: 1px solid #e5e7eb; }
.orig summary { cursor: pointer; font-size: 13px; color: #6b7280; }
.orig .id { display: flex; gap: 12px; margin: 6px 0 4px; font-size: 12px; color: #8a97a8; }
.orig .id a { color: #2563eb; }
.en { margin: 0 0 6px; font-size: 13px; line-height: 1.6; color: #374151; white-space: pre-wrap; }
.orig pre { max-height: 360px; overflow: auto; margin: 0; padding: 8px; background: #f8fafc; font-size: 12px; line-height: 1.5; white-space: pre-wrap; word-break: break-word; }
.status { color: #b91c1c; }
@media (max-width: 760px) { .bar input { flex: 1; width: auto; } }
</style>
