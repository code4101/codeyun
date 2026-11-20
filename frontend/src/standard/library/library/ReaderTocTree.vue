<script setup lang="ts">
import ChevronIcon from '@lingnet/ChevronIcon.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { readerTreeAncestors, readerTreeRows, type ReaderTreeItem } from './readerTree'
const props = defineProps<{ items: ReaderTreeItem[]; activeId: string; storageKey: string; expandAll?: boolean; defaultExpandDepth?: number; label?: string }>()
const emit = defineEmits<{ select: [id: string] }>()
const saved = ref<Set<string> | null>(null)
const navigation = ref<HTMLElement>()
watch(() => props.storageKey, key => {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) || 'null')
    saved.value = Array.isArray(value) ? new Set(value.filter((id): id is string => typeof id === 'string')) : null
  } catch { saved.value = null }
}, { immediate: true })
const defaults = computed(() => new Set(props.defaultExpandDepth === undefined ? [] :
  readerTreeRows(props.items, new Set()).filter(row => row.hasChildren && row.depth >= props.defaultExpandDepth!).map(row => row.id)))
const collapsed = computed(() => saved.value ?? defaults.value)
watch([() => props.activeId, () => props.items], ([id]) => {
  if (!id) return
  const ancestors = readerTreeAncestors(props.items, id)
  if (ancestors.some(parent => collapsed.value.has(parent))) {
    const next = new Set(collapsed.value)
    for (const parent of ancestors) next.delete(parent)
    saved.value = next
  }
  void nextTick(() => navigation.value?.querySelector('[aria-current="location"]')?.scrollIntoView?.({ block: 'nearest' }))
}, { immediate: true })
const rows = computed(() => readerTreeRows(props.items, props.expandAll ? new Set() : collapsed.value))
// 纯叶子列表无需箭头槽；树形目录保留占位，使同层条目的文字对齐。
const hasBranches = computed(() => rows.value.some(item => item.hasChildren))
function toggle(id: string) {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id); else next.add(id)
  saved.value = next
  try { localStorage.setItem(props.storageKey, JSON.stringify([...next])) } catch { /* Session-only preference. */ }
}
</script>

<template>
  <nav ref="navigation" class="reader-tree" :aria-label="label || '全书目录'">
    <div v-for="item in rows" :key="item.id" class="reader-tree-row" :class="{ active: item.id === activeId }" :style="{ paddingLeft: `calc(${item.depth} * var(--reader-tree-indent, 12px))` }">
      <button v-if="item.hasChildren" class="reader-tree-toggle" type="button" :aria-expanded="expandAll || !collapsed.has(item.id)" :aria-label="`${collapsed.has(item.id) ? '展开' : '收起'}${item.title}`" @click="toggle(item.id)"><ChevronIcon :direction="expandAll || !collapsed.has(item.id) ? 'down' : 'right'" /></button>
      <span v-else-if="hasBranches" class="reader-tree-toggle" />
      <button type="button" class="reader-tree-target" :title="item.title" :aria-current="item.id === activeId ? 'location' : undefined" @click="emit('select', item.id)">
        <span v-if="item.number" class="reader-tree-number">{{ item.number }}</span>{{ item.title }}
      </button>
    </div>
  </nav>
</template>

<style scoped>
.reader-tree { box-sizing: border-box; flex: 1; min-width: 0; min-height: 0; overflow: auto; background: var(--reader-panel); }
.reader-tree-row { display: flex; align-items: center; min-height: 32px; border-radius: 4px; }
.reader-tree-row:hover { background: var(--reader-hover); }
.reader-tree-row.active { background: var(--reader-active); color: var(--reader-active-text); font-weight: 700; }
.reader-tree-toggle { flex: 0 0 var(--reader-tree-toggle-width, 16px); width: var(--reader-tree-toggle-width, 16px); padding: 0; }
.reader-tree-target { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; padding: 6px 2px; }
button { border: 0; background: transparent; color: inherit; font: inherit; font-size: 13px; cursor: pointer; }
.reader-tree-number { margin-right: .4em; color: var(--reader-muted); font-variant-numeric: tabular-nums; }
</style>
