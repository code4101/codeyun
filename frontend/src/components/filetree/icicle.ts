/**
 * 冰柱图（文件结构统一展示）的纯逻辑：扁平文件清单 → 目录树 → 可见节点 → 版面。
 * 高度按大小取对数：以当前可见条目里最小的 bytes+1 为一个单位，每大十倍多一个单位。
 * 文件多时只画一部分：初始按预算逐层展开；单个目录子项多时只列最大的 cap 项（仍按名字顺序排），其余并成「… 还有 N 项」。
 * .git、node_modules 这类噪声目录不自动展开，挑选时排最后。
 */
import { hierarchy, partition, type HierarchyNode } from 'd3-hierarchy'

export * from '@/lib/lingnet/filetree/tree'
import { DEFAULTS, visibleChildren, type Tree, type Options } from '@/lib/lingnet/filetree/tree'

export interface Rect { node: HierarchyNode<Tree>; x: number; y: number; w: number; h: number }
export const isDir = (t: Tree) => !!t.children
export const labelOf = (t: Tree) => isDir(t) ? `${t.name}/` : t.name

/** 版面：每层一列，列宽按该层最长的名字自适应（上限 maxCol），有带说明（noted）的格子时至少 noteCol；measure 量文字宽度。 */
export function layoutIcicle(root: Tree, collapsed: Set<string>, limit: Map<string, number>, measure: (s: string) => number, o: Options = DEFAULTS, noted: (t: Tree) => boolean = () => false) {
  const shown = hierarchy(root, d => d.children && !collapsed.has(d.path) ? visibleChildren(d, limit, o) : undefined)
  const leaves = shown.leaves()
  if (!root.children?.length) return { width: 0, height: 0, rects: [] as Rect[] }
  const base = Math.min(...leaves.map(n => n.data.bytes + 1))
  const summed = shown.sum(d => d.path && (!d.children || collapsed.has(d.path)) ? 1 + Math.log10((d.bytes + 1) / base) : 0)
  const height = Math.round(summed.value! * o.row)
  // 根节点不画，只用 partition 算纵向位置
  const r = partition<Tree>().size([height, 1]).padding(o.gap)(summed)
  const nodes = r.descendants().filter(n => n.depth > 0)
  const widths = Array.from({ length: r.height }, (_, i) => {
    const col = nodes.filter(n => n.depth === i + 1)
    const w = Math.min(o.maxCol, Math.ceil(Math.max(...col.map(n => measure(labelOf(n.data)) + (isDir(n.data) ? o.arrow : 0))) + o.pad))
    return col.some(n => noted(n.data)) ? Math.max(w, o.noteCol) : w
  })
  const xs = widths.map((_, i) => widths.slice(0, i).reduce((s, w) => s + w + o.gap, 0))
  return {
    width: xs[xs.length - 1]! + widths[widths.length - 1]!,
    height,
    rects: nodes.map(n => ({ node: n as HierarchyNode<Tree>, x: xs[n.depth - 1]!, y: n.x0, w: widths[n.depth - 1]!, h: n.x1 - n.x0 })),
  }
}
