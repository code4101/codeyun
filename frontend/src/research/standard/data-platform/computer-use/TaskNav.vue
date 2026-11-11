<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import { errorMessage, http } from '@/research/api/http'
import { API, taskPath, type TaskRow } from './runs'

/** 「题目」tab 左侧的题目列表：当前在用的题按出题先后排，历史版本和停用的题收在下方折叠；点哪道右边就显示哪道。 */
const props = defineProps<{ active: string }>()
const emit = defineEmits<{ loaded: [first: string] }>()

const tasks = ref<TaskRow[]>([])
const error = ref('')
const loading = ref(true)
onMounted(async () => {
  try {
    tasks.value = (await http.get<{ tasks: TaskRow[] }>(`${API}/tasks`)).data.tasks
    if (current.value.length) emit('loaded', current.value[0]!.name)
  } catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
})
const byOrder = (a: TaskRow, b: TaskRow) => a.order - b.order || a.name.localeCompare(b.name)
const current = computed(() => tasks.value.filter(t => t.current && !t.retired).sort(byOrder))
const old = computed(() => tasks.value.filter(t => !t.current || t.retired).sort(byOrder))
// 当前看的是历史版本时，折叠区默认展开
const oldOpen = computed(() => old.value.some(t => t.name === props.active))
</script>

<template>
  <nav class="task-nav" aria-label="题目">
    <div v-if="error" class="status">{{ error }}</div>
    <div v-else-if="loading" class="status" role="status">正在加载题目…</div>
    <div v-else-if="!tasks.length" class="status" role="status">暂无题目，请检查项目题包及登记文件是否已导入。</div>
    <RouterLink v-for="t in current" :key="t.name" :to="taskPath(t.name)" :class="{ on: t.name === active }" :title="t.description">
      {{ t.family }}<small v-if="t.version">{{ t.version }}</small>
    </RouterLink>
    <details v-if="old.length" :open="oldOpen">
      <summary>历史版本与停用（{{ old.length }}）</summary>
      <RouterLink v-for="t in old" :key="t.name" :to="taskPath(t.name)" :class="{ on: t.name === active }" :title="t.retired || t.description">
        {{ t.family }}<small>{{ t.version || t.name }}</small>
      </RouterLink>
    </details>
  </nav>
</template>

<style scoped>
.task-nav { display: flex; flex-direction: column; gap: 1px; font-size: 13px; }
.status { color: #b91c1c; font-size: 12px; }
a { display: block; padding: 4px 8px; border-radius: 4px; color: #404040; text-decoration: none; line-height: 1.5; }
a:hover { background: #f5f5f5; color: #111; }
a.on { background: #f0f0f0; color: #111; font-weight: 600; }
small { margin-left: 6px; color: #a3a3a3; font-size: 11px; font-weight: 400; }
details { margin-top: 10px; }
summary { padding: 2px 8px; color: #737373; font-size: 12px; cursor: pointer; }
</style>
