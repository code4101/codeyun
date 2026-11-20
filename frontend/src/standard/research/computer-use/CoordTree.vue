<script setup lang="ts">
import { computed } from 'vue'
import { RouterLink, type RouteLocationRaw } from 'vue-router'
import { leavesOf, surfaceTag, type CoordNode, type CoordTask } from './coords'

/**
 * 出题坐标的可折叠树：一行一个节点（编号、名称、哪些题标在这里），点行选中看详情（真链接，可新标签打开），
 * 点三角折叠；分支行显示「有题的叶子 / 叶子总数」。visible 给出时只显示其中的节点（筛选结果），并自动展开；
 * keep 给出时也只显示其中的节点，但不改折叠状态（按界面形态筛选用）。
 */
const props = defineProps<{
  roots: CoordNode[]
  selected: string
  expanded: Set<string>
  visible: Set<string> | null
  keep?: Set<string> | null
  tasksOf: (id: string) => { task: CoordTask; index: number }[]
  taskColor: (i: number) => string
  to: (id: string) => RouteLocationRaw
}>()
const emit = defineEmits<{ toggle: [id: string] }>()

interface Row { node: CoordNode; depth: number; open: boolean }
const rows = computed(() => {
  const out: Row[] = []
  const walk = (n: CoordNode, depth: number) => {
    if ((props.visible && !props.visible.has(n.id)) || (props.keep && !props.keep.has(n.id))) return
    const open = !!n.children?.length && (props.visible ? true : props.expanded.has(n.id))
    out.push({ node: n, depth, open })
    if (open) n.children!.forEach(c => walk(c, depth + 1))
  }
  props.roots.forEach(r => walk(r, 0))
  return out
})
function coverage(n: CoordNode) {
  const leaves = leavesOf(n)
  return `${leaves.filter(l => props.tasksOf(l.id).length).length}/${leaves.length}`
}
</script>

<template>
  <ul class="tree" role="tree">
    <li v-for="r in rows" :key="r.node.id" role="treeitem" :aria-expanded="r.node.children?.length ? r.open : undefined"
      :class="['row', `d${r.depth}`, { on: selected === r.node.id, leaf: !r.node.children?.length }]">
      <button v-if="r.node.children?.length" type="button" class="caret" :class="{ open: r.open }" :aria-label="r.open ? '收起' : '展开'"
        @click="emit('toggle', r.node.id)" />
      <span v-else class="caret-space" />
      <RouterLink :to="to(r.node.id)" class="link" @click="r.node.children?.length && !r.open && emit('toggle', r.node.id)">
        <span class="id">{{ r.node.id }}</span>
        <span class="name">{{ r.node.name }}</span>
        <span v-if="r.node.star" class="star" title="有真实案例、能造仿真站，优先出题">★</span>
        <span v-if="surfaceTag(r.node)" class="surf" :title="surfaceTag(r.node) === '+桌面' ? '网页和桌面客户端都常见' : `只在${surfaceTag(r.node)}上出现`">{{ surfaceTag(r.node) }}</span>
      </RouterLink>
      <span class="tasks">
        <template v-if="r.node.children?.length"><span class="cov" title="有题标到的叶子 / 叶子总数">{{ coverage(r.node) }}</span></template>
        <template v-else>
          <i v-for="t in tasksOf(r.node.id)" :key="t.task.title" class="dot" :class="{ retired: t.task.retired }"
            :style="{ background: taskColor(t.index) }" :title="t.task.title + (t.task.retired ? '（已停用）' : '')" />
        </template>
      </span>
    </li>
  </ul>
</template>

<style scoped>
.tree { margin: 0; padding: 0; list-style: none; }
.row { display: flex; align-items: center; gap: 2px; min-height: 28px; padding-right: 8px; border-radius: 4px; }
.row:hover { background: #f4f6f8; }
.row.on { background: #e8f2ff; }
.row.d1 { padding-left: 18px; }
.row.d2 { padding-left: 36px; }
.caret, .caret-space { flex: none; width: 18px; height: 22px; }
.caret { position: relative; padding: 0; border: 0; background: transparent; cursor: pointer; }
.caret::before {
  content: ''; position: absolute; top: 8px; left: 6px; border: 4px solid transparent; border-left: 5px solid #9aa4b2; border-right: 0;
  transition: transform .12s;
}
.caret.open::before { transform: rotate(90deg); }
.link { display: flex; flex: 1; align-items: baseline; gap: 8px; min-width: 0; padding: 4px 0; color: #26384d; text-decoration: none; }
.id { flex: none; min-width: 22px; color: #8a97a8; font: 12px ui-monospace, 'SF Mono', Menlo, monospace; }
.name { min-width: 0; overflow-wrap: anywhere; }
.d0 .name { font-weight: 700; color: #173454; }
.d0 .id { font-weight: 700; color: #173454; }
.row:not(.leaf).d1 .name { font-weight: 600; }
.on .name { color: #1767c7; }
.star { flex: none; color: #d97706; font-size: 12px; }
.surf { flex: none; padding: 0 5px; border-radius: 3px; background: #eef2ff; color: #4f46e5; font-size: 11px; line-height: 16px; }
.tasks { display: flex; flex: none; align-items: center; gap: 3px; min-width: 40px; justify-content: flex-end; }
.cov { color: #8a97a8; font-size: 12px; font-variant-numeric: tabular-nums; }
.dot { width: 9px; height: 9px; border-radius: 50%; }
.dot.retired { opacity: .3; }
</style>
