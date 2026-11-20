<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'

/** 可折叠树：正文目录大纲、文档库的文章目录共用，高亮当前项（参考 CodeYun 图书馆的 ReaderTocTree）。 */
export interface OutlineItem { id: string; title: string; level: number }

const props = withDefaults(defineProps<{ items: OutlineItem[]; activeId: string; head?: string; empty?: string }>(), { head: '目录大纲', empty: '正文没有标题。' })
const emit = defineEmits<{ select: [id: string] }>()

const collapsed = ref(new Set<string>())
const navigation = ref<HTMLElement>()

// 每项的父级：往前找第一个层级更浅的标题
const parents = computed(() => {
  const stack: OutlineItem[] = []
  return props.items.map(item => {
    while (stack.length && stack[stack.length - 1]!.level >= item.level) stack.pop()
    const parent = stack[stack.length - 1]?.id ?? ''
    stack.push(item)
    return parent
  })
})
const minLevel = computed(() => Math.min(...props.items.map(item => item.level)))
const rows = computed(() => props.items.map((item, index) => {
  const ancestors: string[] = []
  for (let p = parents.value[index]; p; p = parents.value[props.items.findIndex(i => i.id === p)]) ancestors.push(p)
  return {
    ...item,
    depth: item.level - minLevel.value,
    hasChildren: parents.value.includes(item.id),
    hidden: ancestors.some(id => collapsed.value.has(id)),
    ancestors,
  }
}).filter(row => !row.hidden))
const hasBranches = computed(() => rows.value.some(row => row.hasChildren))

watch(() => props.items.map(item => item.title).join('\n'), () => { collapsed.value = new Set() })
watch(() => props.activeId, id => {
  const index = props.items.findIndex(item => item.id === id)
  if (index < 0) return
  const next = new Set(collapsed.value)
  for (let p = parents.value[index]; p; p = parents.value[props.items.findIndex(i => i.id === p)]) next.delete(p)
  collapsed.value = next
  void nextTick(revealActive)
})

// 只滚动目录自身：scrollIntoView 会连带滚动正文所在的 main，打断正在进行的平滑跳转
function revealActive() {
  const nav = navigation.value
  const row = nav?.querySelector<HTMLElement>('[aria-current="location"]')
  if (!nav || !row) return
  const navRect = nav.getBoundingClientRect()
  const rowRect = row.getBoundingClientRect()
  if (rowRect.top < navRect.top) nav.scrollTop -= navRect.top - rowRect.top + 8
  else if (rowRect.bottom > navRect.bottom) nav.scrollTop += rowRect.bottom - navRect.bottom + 8
}

function toggle(id: string) {
  const next = new Set(collapsed.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  collapsed.value = next
}
</script>

<template>
  <nav ref="navigation" class="outline" :aria-label="head">
    <div class="head"><span>{{ head }}</span><slot name="actions" /></div>
    <p v-if="!items.length" class="empty">{{ empty }}</p>
    <div
      v-for="row in rows" :key="row.id" class="row" :class="{ active: row.id === activeId, top: row.depth === 0 }"
      :style="{ paddingLeft: `${row.depth * 12}px` }"
    >
      <button
        v-if="row.hasChildren" class="toggle" type="button" :aria-expanded="!collapsed.has(row.id)"
        :aria-label="`${collapsed.has(row.id) ? '展开' : '收起'}${row.title}`" @click="toggle(row.id)"
      >{{ collapsed.has(row.id) ? '▸' : '▾' }}</button>
      <span v-else-if="hasBranches" class="toggle" />
      <button
        type="button" class="target" v-overflow-title="row.title" :aria-current="row.id === activeId ? 'location' : undefined"
        @click="emit('select', row.id)"
      >{{ row.title }}</button>
    </div>
  </nav>
</template>

<style scoped>
.outline { box-sizing: border-box; max-height: calc(100vh - 120px); overflow: auto; padding: 8px 6px; background: #fff; border: 1px solid #e3e9f0; border-radius: 6px; }
.head { display: flex; align-items: center; justify-content: space-between; padding: 2px 6px 6px; font-size: 12px; font-weight: 600; color: #708196; }
.empty { margin: 4px 6px; font-size: 12px; color: #708196; }
.row { display: flex; align-items: center; min-height: 28px; border-radius: 4px; color: #26384d; }
.row:hover { background: #f2f5f8; }
.row.top { font-weight: 600; color: #173454; }
.row.active { background: #e8f2ff; color: #1767c7; font-weight: 700; }
.toggle { flex: 0 0 16px; width: 16px; padding: 0; color: #8a99ab; }
.target { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: left; padding: 5px 2px; }
button { border: 0; background: transparent; color: inherit; font: inherit; font-size: 13px; cursor: pointer; }
</style>
