/** 微信机器人页的纯版面逻辑：分组段、拖放落点、同列控件宽度。不依赖 Vue，便于单测。 */

export interface GroupedRow {
  id: string
  group: string
}

export interface GroupHeader {
  id: string
  header: true
  group: string
  count: number
  position: number
}

export type RowItem<R extends GroupedRow> = R & { header: false; indexInGroup: number; groupSize: number }
export type LayoutItem<R extends GroupedRow> = GroupHeader | RowItem<R>

/** 零起始分组位置转为 Excel 列标：0=A，25=Z，26=AA。 */
export function groupOrderLabel(index: number): string {
  let label = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) {
    label = String.fromCharCode(65 + (n - 1) % 26) + label
  }
  return label
}

/** 表格只展示末级目录，完整路径留在配置浮层。兼容 Windows 与 POSIX 路径。 */
export function directoryLabel(path: string): string {
  return path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || path || '设置目录'
}

/** 分组段顺序：保存的分组（含空的新建分组）在前，其余按首次出现，未分组（''）始终最后。 */
export function groupSequence(rows: GroupedRow[], groupOrder: string[]): string[] {
  const present = [...new Set(rows.map((r) => r.group).filter(Boolean))]
  return [...new Set(groupOrder.filter(Boolean)), ...present.filter((g) => !groupOrder.includes(g)), '']
}

/** 组头 + 组内行；空的命名组也有组头（可拖入）；未分组没有成员时不显示。折叠的组只留组头。 */
export function buildItems<R extends GroupedRow>(rows: R[], groupOrder: string[], collapsed: Set<string>): LayoutItem<R>[] {
  const result: LayoutItem<R>[] = []
  groupSequence(rows, groupOrder).forEach((group, position) => {
    const members = rows.filter((r) => r.group === group)
    if (!group && !members.length) return
    result.push({ id: `group:${group}`, header: true, group, count: members.length, position })
    if (collapsed.has(group)) return
    members.forEach((r, i) => result.push({ ...r, header: false, indexInGroup: i, groupSize: members.length }))
  })
  return result
}

/**
 * 行从 oldIndex 拖到 newIndex 后：它属于上方最近的组头；返回新分组与全部行的新顺序。
 * 落在折叠组的组头下面时放到该组末尾。
 */
export function dropRow<R extends GroupedRow>(
  items: LayoutItem<R>[], rows: R[], groupOrder: string[], collapsed: Set<string>, oldIndex: number, newIndex: number,
): { group: string; order: R[] } | null {
  const dragged = items[oldIndex]
  if (!dragged || dragged.header) return null
  const moved = [...items]
  moved.splice(oldIndex, 1)
  moved.splice(newIndex, 0, dragged)
  let group: string | null = null
  for (let i = newIndex - 1; i >= 0; i -= 1) {
    const item = moved[i]
    if (item?.header) {
      group = item.group
      break
    }
  }
  if (group === null) return null
  const target = rows.find((r) => r.id === dragged.id)
  if (!target) return null
  const next = { ...target, group }
  const order = groupSequence([...rows.filter((r) => r.id !== dragged.id), next], groupOrder).flatMap((g) => {
    const others = rows.filter((r) => r.group === g && r.id !== dragged.id)
    if (g !== group) return others
    if (collapsed.has(g)) return [...others, next]
    const visible = moved.filter((it): it is RowItem<R> => !it.header && (it.id === dragged.id || it.group === g))
    return visible.map((it) => (it.id === dragged.id ? next : rows.find((r) => r.id === it.id)!))
  })
  return { group, order }
}

/** 文字宽度估算（px，12px 字号）：中日韩字符按 12，其余按 7。 */
export function textWidth(text: string): number {
  let width = 0
  for (const ch of text) width += /[⺀-￿]/.test(ch) ? 12 : 7
  return width
}

/** 同一列下拉框统一宽度：按这一列最长选项定，留出内边距与箭头。 */
export function selectWidth(labels: string[], min = 56): number {
  return Math.max(min, ...labels.map((l) => textWidth(l) + 36))
}

/** 输入框宽度：按这一列最长内容定，限定上下界。 */
export function inputWidth(values: string[], min = 120, max = 420): number {
  return Math.min(max, Math.max(min, ...values.map((v) => textWidth(v) + 24)))
}

/** 新建分组的默认名：不与现有分组重名。 */
export function newGroupName(existing: string[], base = '新分组'): string {
  if (!existing.includes(base)) return base
  let n = 2
  while (existing.includes(`${base}${n}`)) n += 1
  return `${base}${n}`
}

export interface Choice<V extends string = string> {
  value: V
  label: string
}

export const GROUP_PLACEHOLDER = { location: '在哪处理', agent: '智能体', trigger: '档位' } as const
/** 组头「本机」的取值：el-select 的空串会被当成未选 */
export const LOCAL_PEER = '__local__'

export const DIRECT_AGENTS: Choice[] = [
  { value: 'cc', label: 'Claude Code' },
  { value: 'cx', label: 'Codex' },
  { value: 'dot', label: 'Codex Dot' },
]
