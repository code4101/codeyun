<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import { buildTree, dirIndex, kindColor, type FileEntry } from './icicle'

/** 冰柱图里选中目录时的简介：说明、统计、下一层的子目录和文件（每次列 PAGE 项，可继续列；点一项即选中它）。 */
const props = defineProps<{
  files: FileEntry[]
  path: string
  /** 目录本身的说明 */
  note?: string
  /** 子项（文件或目录）的一句话说明，按完整路径 */
  notes?: Record<string, string>
}>()
const emit = defineEmits<{ select: [path: string] }>()

const PAGE = 50
const dir = computed(() => dirIndex(buildTree(props.files)).get(props.path))
const shown = ref(PAGE)
watch(() => props.path, () => { shown.value = PAGE })
const kids = computed(() => dir.value?.children ?? [])
const size = (n: number) => n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : n < 1024 ** 3 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${(n / 1024 ** 3).toFixed(2)} GB`
</script>

<template>
  <div v-if="dir" class="dir-summary">
    <p v-if="note" class="note">{{ note }}</p>
    <p class="stat">{{ dir.files }} 份文件 · {{ size(dir.bytes) }} · 下一层 {{ kids.length }} 项</p>
    <slot />
    <ul>
      <li v-for="c in kids.slice(0, shown)" :key="c.path">
        <button type="button" @click="emit('select', c.path)">
          <i :style="{ background: c.children ? '#d4d4d4' : c.entry?.color ?? kindColor(c.name) }" />
          <span class="name"><code>{{ c.name }}{{ c.children ? '/' : '' }}</code><small>{{ c.children ? `${c.files} 份 · ` : '' }}{{ size(c.bytes) }}</small></span>
          <span v-if="notes?.[c.path]" class="desc">{{ notes[c.path] }}</span>
        </button>
      </li>
    </ul>
    <button v-if="kids.length > shown" type="button" class="more" @click="shown += PAGE">再列 {{ Math.min(PAGE, kids.length - shown) }} 项（还有 {{ kids.length - shown }} 项）</button>
  </div>
</template>

<style scoped>
.dir-summary { padding: 10px 14px; font-size: 13px; line-height: 1.6; color: #262626; }
.note { margin: 0 0 8px; }
.stat { margin: 0 0 8px; color: #737373; font-size: 12px; }
ul { margin: 0; padding: 0; list-style: none; border-top: 1px solid #f0f0f0; }
li button { display: grid; grid-template-columns: 9px minmax(0, 1fr); gap: 2px 8px; align-items: center; width: 100%; padding: 6px 4px; border: 0; border-bottom: 1px solid #f0f0f0; background: none; text-align: left; cursor: pointer; }
li button:hover { background: #fafafa; }
li i { display: inline-block; width: 9px; height: 9px; border-radius: 2px; }
.name { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.name code { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 12px ui-monospace, 'SF Mono', Menlo, monospace; }
.name small { margin-left: auto; color: #a3a3a3; font-size: 11px; white-space: nowrap; }
.desc { grid-column: 2; color: #737373; font-size: 12px; line-height: 1.45; }
.more { margin-top: 8px; padding: 2px 10px; border: 1px solid #e5e5e5; background: #fff; color: #525252; font-size: 12px; cursor: pointer; }
</style>
