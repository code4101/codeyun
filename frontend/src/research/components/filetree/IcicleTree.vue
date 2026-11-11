<script setup lang="ts">
import { computed, ref, watch } from 'vue'

import { buildTree, DEFAULTS, dirIndex, initialCollapsed, isDir, kindColor, labelOf, layoutIcicle, reveal, shownCount, type FileEntry, type Tree } from './icicle'

/**
 * 文件结构统一用的冰柱图：目录自左向右展开，每层一列，高度按大小取对数。
 * 点格子是查看（emit select，文件或目录都可以选）；目录格左端的箭头或双击目录格展开 / 折叠，Alt 连同子目录；
 * 有说明（notes）的格子空间够时把说明直接写在名字下面，放不下的截断，悬停看全文；
 * 「… 还有 N 项」格点一下再列一批。选中的东西被折叠或藏住时自动露出来。
 */
const props = defineProps<{
  files: FileEntry[]
  selected: string
  /** 金边强调的路径（如必要 Skill） */
  highlight?: Set<string>
  /** 图上方的说明里补一句「金边」代表什么 */
  highlightLabel?: string
  /** 文件或目录的说明（目录路径不带末尾斜杠） */
  notes?: Record<string, string>
}>()
const emit = defineEmits<{ select: [path: string] }>()

const o = DEFAULTS
const tree = computed(() => buildTree(props.files))
const collapsed = ref(new Set<string>())
const limit = ref(new Map<string, number>())
watch(tree, root => {
  collapsed.value = initialCollapsed(root, o)
  limit.value = new Map()
  if (props.selected) show(props.selected)
}, { immediate: true })

function show(path: string) {
  const next = reveal(tree.value, path, collapsed.value, limit.value, o)
  collapsed.value = next.collapsed
  limit.value = next.limit
}
watch(() => props.selected, path => { if (path) show(path) })

function toggle(path: string, deep: boolean) {
  const next = new Set(collapsed.value)
  const open = next.has(path)
  for (const p of deep ? [...dirIndex(tree.value).keys()].filter(p => p === path || p.startsWith(path + '/')) : [path]) {
    if (open) next.delete(p)
    else next.add(p)
  }
  collapsed.value = next
}
function showMore(dir: string) {
  const t = dirIndex(tree.value).get(dir)!
  limit.value = new Map(limit.value).set(dir, Math.min(t.children!.length, shownCount(t, limit.value, o) + o.step))
}

const FONT = '12px ui-monospace, "SF Mono", Menlo, monospace'
const NOTE_FONT = '11.5px system-ui, -apple-system, "PingFang SC", sans-serif'
const NOTE_LINE = 15
let ctx: CanvasRenderingContext2D | null = null
const widths = new Map<string, number>()
function measureWith(font: string, s: string) {
  const key = font + '\u0000' + s
  let w = widths.get(key)
  if (w === undefined) {
    ctx ??= document.createElement('canvas').getContext('2d')
    if (ctx) ctx.font = font
    widths.set(key, w = ctx ? ctx.measureText(s).width : s.length * 7.3)
  }
  return w
}
const measure = (s: string) => measureWith(FONT, s)
function clip(s: string, px: number, m = measure) {
  if (m(s) <= px) return s
  let n = s.length
  while (n > 1 && m(s.slice(0, n) + '…') > px) n--
  return n > 1 ? s.slice(0, n) + '…' : ''
}
/** 说明按宽度折行，最多 lines 行，放不下的最后一行加省略号 */
function wrap(s: string, px: number, lines: number): string[] {
  const m = (x: string) => measureWith(NOTE_FONT, x)
  const out: string[] = []
  let rest = s.replace(/\s+/g, ' ').trim()
  while (rest && out.length < lines) {
    let n = rest.length
    while (n > 1 && m(rest.slice(0, n)) > px) n--
    if (out.length === lines - 1 && n < rest.length) { out.push(clip(rest, px, m)); break }
    out.push(rest.slice(0, n))
    rest = rest.slice(n).trimStart()
  }
  return out
}
const noteOf = (t: Tree) => (t.more ? '' : props.notes?.[t.path]) ?? ''
const noteLines = (r: { node: { data: Tree }; w: number; h: number }) => {
  const note = noteOf(r.node.data)
  const lines = Math.floor((r.h - 26) / NOTE_LINE)
  return note && lines > 0 ? wrap(note, r.w - o.pad, lines) : []
}

const layout = computed(() => layoutIcicle(tree.value, collapsed.value, limit.value, measure, o, t => !!noteOf(t)))

const size = (n: number) => n < 1024 ? `${n} B` : n < 1024 ** 2 ? `${(n / 1024).toFixed(1)} KB` : n < 1024 ** 3 ? `${(n / 1024 ** 2).toFixed(1)} MB` : `${(n / 1024 ** 3).toFixed(2)} GB`
const DIR_FILL = ['#f5f5f5', '#efefef', '#e7e7e7', '#dedede']
const fill = (t: Tree, depth: number) => t.entry ? t.entry.color ?? kindColor(t.name) : t.more ? '#fafafa' : DIR_FILL[Math.min(depth - 1, 3)]
const tipOf = (t: Tree) => t.entry ? `${t.path}\n${size(t.bytes)}`
  : t.more ? `${t.more.count} 项 · ${t.files} 份文件 · ${size(t.bytes)}\n点击再列 ${Math.min(o.step, t.more.count)} 项`
    : `${t.path}/\n${t.files} 份文件 · ${size(t.bytes)}`
const tip = (t: Tree) => noteOf(t) ? `${tipOf(t)}\n${noteOf(t)}` : tipOf(t)
const click = (t: Tree) => t.more ? showMore(t.more.dir) : emit('select', t.path)
const lit = (t: Tree) => !!props.highlight?.has(t.path)
</script>

<template>
  <div class="icicle">
    <p class="hint">高度按大小取对数，最小的条目为一格、每大十倍多一格 · 点格子查看，点 ▸ 或双击目录展开 / 折叠（按住 Alt 连同子目录）<template v-if="highlightLabel"> · <b>金边</b>是{{ highlightLabel }}</template></p>
    <p v-if="!files.length" class="hint">没有文件。</p>
    <svg v-else :width="layout.width" :height="layout.height" :viewBox="`0 0 ${layout.width} ${layout.height}`" class="chart" role="tree" aria-label="文件结构">
      <g v-for="r in layout.rects" :key="r.node.data.path" :transform="`translate(${r.x},${r.y})`" class="node"
         :class="{ file: !!r.node.data.entry, dir: isDir(r.node.data), more: !!r.node.data.more, on: !!selected && selected === r.node.data.path }"
         role="treeitem" :aria-expanded="isDir(r.node.data) ? !collapsed.has(r.node.data.path) : undefined" @click="click(r.node.data)" @dblclick="isDir(r.node.data) && toggle(r.node.data.path, $event.altKey)">
        <title>{{ tip(r.node.data) }}</title>
        <rect :width="r.w" :height="Math.max(r.h, 0)" :fill="fill(r.node.data, r.node.depth)" :fill-opacity="r.node.data.entry ? .85 : 1"
              :stroke="lit(r.node.data) ? '#f59e0b' : 'none'" :stroke-width="lit(r.node.data) ? 3 : 0" />
        <text v-if="r.h >= 13" :x="7 + (isDir(r.node.data) ? o.arrow : 0)" :y="Math.min(r.h / 2 + 4, 17)" :class="{ light: !!r.node.data.entry }">
          {{ clip(labelOf(r.node.data), r.w - o.pad - (isDir(r.node.data) ? o.arrow : 0)) }}
        </text>
        <text v-for="(line, i) in noteLines(r)" :key="i" :x="7" :y="17 + NOTE_LINE * (i + 1)" class="note" :class="{ light: !!r.node.data.entry }">{{ line }}</text>
        <g v-if="isDir(r.node.data)" class="arrow" @click.stop="toggle(r.node.data.path, $event.altKey)" @dblclick.stop>
          <title>{{ collapsed.has(r.node.data.path) ? '展开' : '折叠' }}（Alt+点连同子目录）</title>
          <rect :width="o.arrow" :height="Math.max(r.h, 0)" />
          <path :d="collapsed.has(r.node.data.path) ? 'M7,8 L12,12 L7,16 Z' : 'M5,9 L13,9 L9,14 Z'" :transform="`translate(0,${Math.min(r.h / 2 - 12, 0)})`" />
        </g>
      </g>
    </svg>
  </div>
</template>

<style scoped>
.hint { max-width: 640px; margin: 0 0 8px; color: #a3a3a3; font-size: 12px; }
.hint b { color: #f59e0b; font-weight: 400; }
.chart { display: block; max-width: none; font: 12px ui-monospace, 'SF Mono', Menlo, monospace; }
.node { cursor: pointer; }
.node text { fill: #404040; pointer-events: none; }
.node text.light { fill: #fff; }
.node text.note { font: 11.5px system-ui, -apple-system, 'PingFang SC', sans-serif; fill: #737373; }
.node text.note.light { fill: rgb(255 255 255 / 85%); }
.node { user-select: none; }
.node.file:hover > rect { fill-opacity: 1; }
.node.dir:hover > rect { fill: #e0e0e0; }
.node.more > rect { stroke: #d4d4d4; stroke-dasharray: 3 3; }
.node.more text { fill: #737373; }
.node.more:hover > rect { fill: #f0f0f0; }
.node.on > rect { stroke: #111; stroke-width: 2.5; }
.arrow rect { fill: transparent; }
.arrow path { fill: #737373; }
.arrow:hover rect { fill: rgb(0 0 0 / 8%); }
.arrow:hover path { fill: #111; }
</style>
