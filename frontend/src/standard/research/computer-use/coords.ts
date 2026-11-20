/** Computer Use 出题坐标的接口类型和汇总（后端 backend/standard/data_platform/computer_use_coords.py）。 */
export interface CoordNode {
  id: string
  name: string
  children?: CoordNode[]
  /** 难点：第一层的定义、第二层的备注 */
  desc?: string
  note?: string
  /** 难点叶子的例子：哪里出现过、在那里是什么样子 */
  examples?: CoordExample[]
  /** 场景叶子 */
  star?: boolean
  systems?: string
  work?: string
  /** 界面形态：web 网页、desktop 桌面客户端与本地文件。不写时难点叶子算两种都有，场景叶子算只有网页 */
  surfaces?: Surface[]
  /** 场景叶子对应的 SkillDep 三级场景点（后端展开出说明和素材） */
  skilldep?: SkillDepPoint[]
}
/** task 我们的题（src 是题名）、paper 论文与基准、practice 从业者踩坑、common 常见情形（无具体出处） */
export type Surface = 'web' | 'desktop'
export const SURFACES: { key: Surface; name: string }[] = [{ key: 'web', name: '网页' }, { key: 'desktop', name: '桌面' }]
/** 叶子的界面形态，按树补默认值：难点不写算两种都有，场景不写算只有网页 */
export function surfacesOf(n: CoordNode): Surface[] {
  return n.surfaces?.length ? n.surfaces : n.id.startsWith('S') ? ['web'] : ['web', 'desktop']
}
/** 树上叶子的形态标记：只标和这棵树默认不同的（场景树标「桌面」或「+桌面」，难点树标只限一种的） */
export function surfaceTag(n: CoordNode): string {
  const s = surfacesOf(n)
  if (s.length === 1) return n.id.startsWith('S') && s[0] === 'web' ? '' : s[0] === 'web' ? '网页' : '桌面'
  return n.id.startsWith('S') ? '+桌面' : ''
}
export interface CoordExample { kind: 'task' | 'paper' | 'practice' | 'common'; src: string; text: string; /** 榜单页的榜 id，点出处名去读论文 */ board?: string }
export interface SkillDepPoint { label: string; name: string; desc: string; domain: string; domain_name: string; materials: { id: string; name: string }[] }
export interface CoordTask { title: string; package: string; retired: string; scenes: string[]; actions: string[]; difficulty: string[] }
export interface ScoreRow { task: string; package: string; check: string; label: string; difficulty: string[]; model: string; score: number; runs: number }
export interface Coords {
  difficulty: CoordNode[]
  scenes: CoordNode[]
  actions: { name: string; desc: string; examples: string[] }[]
  combos: { title: string; scenes: string[]; has_task: boolean }[]
  scene_sources: string
  scene_note: string
  rules: string[]
  tasks: CoordTask[]
  scores: ScoreRow[]
}


const TASK_COLORS = ['#2563eb', '#db2777', '#16a34a', '#ca8a04', '#9333ea', '#0891b2']
export const taskColor = (i: number) => TASK_COLORS[i % TASK_COLORS.length] ?? '#525252'

export function leavesOf(n: CoordNode): CoordNode[] {
  return n.children?.length ? n.children.flatMap(leavesOf) : [n]
}
export function indexNodes(roots: CoordNode[]) {
  const map = new Map<string, { node: CoordNode; parents: CoordNode[] }>()
  const walk = (n: CoordNode, parents: CoordNode[]) => {
    map.set(n.id, { node: n, parents })
    n.children?.forEach(c => walk(c, [...parents, n]))
  }
  roots.forEach(r => walk(r, []))
  return map
}

/** 某个节点下各模型的得分：先把每个考点在该模型上的得分率平均，再对节点下所有标到的考点取平均。 */
export function modelScores(rows: ScoreRow[], leafIds: Set<string>) {
  const by = new Map<string, { sum: number; checks: number; runs: number }>()
  for (const r of rows) {
    if (!r.difficulty.some(d => leafIds.has(d))) continue
    const s = by.get(r.model) ?? { sum: 0, checks: 0, runs: 0 }
    s.sum += r.score; s.checks += 1; s.runs += r.runs
    by.set(r.model, s)
  }
  return [...by.entries()].map(([model, s]) => ({ model, score: s.sum / s.checks, checks: s.checks, runs: s.runs }))
}
export const pct = (x: number) => `${Math.round(x * 100)}%`
