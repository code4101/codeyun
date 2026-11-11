<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import SheetGrid from '@/research/components/sheet/SheetGrid.vue'
import type { FileView } from './runs'

/** 题包输入文件、运行产物的预览：xlsx 按工作表切换、通用表格只读显示；其余按文本显示。 */
const props = defineProps<{ view: FileView; name: string }>()
const sheetIndex = ref(0)
watch(() => props.view, () => { sheetIndex.value = 0 })
const sheet = computed(() => (props.view.kind === 'xlsx' ? props.view.sheets[sheetIndex.value] : null))
const grid = ref<InstanceType<typeof SheetGrid> | null>(null)
</script>

<template>
  <div class="file-preview">
    <template v-if="view.kind === 'xlsx'">
      <div class="sheets">
        <button v-for="(s, i) in view.sheets" :key="s.name" type="button" :class="{ on: i === sheetIndex }" @click="sheetIndex = i">{{ s.name }}</button>
        <button v-if="sheet?.columns.length" type="button" class="dl" @click="grid?.downloadXlsx(name.replace(/\.xlsx$/, '') + '-' + sheet.name + '.xlsx', sheet.name)">下载 xlsx</button>
      </div>
      <SheetGrid v-if="sheet?.columns.length" :key="name + sheet.name" ref="grid" :model-value="sheet.rows" :columns="sheet.columns" read-only :height="420" />
      <div v-else class="empty">空表</div>
    </template>
    <pre v-else-if="view.kind === 'text'" class="text">{{ view.text }}</pre>
  </div>
</template>

<style scoped>
.sheets { display: flex; flex-wrap: wrap; gap: 2px; margin-bottom: 6px; }
.sheets button { padding: 3px 10px; border: 1px solid transparent; border-radius: 4px; background: transparent; color: #737373; font: inherit; font-size: 13px; cursor: pointer; }
.sheets button.on { border-color: #d4d4d4; background: #fff; color: #111; }
.sheets .dl { margin-left: 8px; color: #8a97a8; }
.sheets .dl:hover { color: var(--el-color-primary, #409eff); }
.empty { color: #a3a3a3; font-size: 13px; }
.text { max-height: 420px; overflow: auto; margin: 0; padding: 8px 10px; border: 1px solid #eee; border-radius: 4px; background: #fafafa; font: 12px/1.6 ui-monospace, Menlo, monospace; white-space: pre-wrap; word-break: break-all; }
</style>
