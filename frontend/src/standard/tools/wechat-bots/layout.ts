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

/** 「在哪处理」：本机由下方智能体处理；转交时由对方设备自己选择智能体。 */
export type Location = 'local' | 'lingnet' | 'device_agent'

export interface Choice<V extends string = string> {
  value: V
  label: string
}

/** 组头下拉的占位文字；灰色占位本身即表明是组设置，也参与本列定宽。 */
export const GROUP_PLACEHOLDER = { location: '在哪处理', agent: '智能体', trigger: '档位' } as const

export const LOCATIONS: Choice<Location>[] = [
  { value: 'local', label: '本机' },
  { value: 'lingnet', label: '转交 Mac 灵网' },
  { value: 'device_agent', label: '转交其他设备' },
]

/** 旧版机器人在本机可选的智能体（processor 取值）。 */
export const LOCAL_AGENTS: Choice[] = [
  { value: 'claude', label: 'Claude Code' },
  { value: 'codex', label: 'Codex' },
  { value: 'ds', label: 'DeepSeek（纯对话）' },
]

/** 直连机器人的智能体（agent 取值），固定在本机。 */
export const DIRECT_AGENTS: Choice[] = [
  { value: 'cc', label: 'Claude Code' },
  { value: 'cx', label: 'Codex' },
]

/** 未来社专用试点，不进下拉，只读显示。 */
export const PILOT_PROCESSORS = ['dots', 'dot_pull']

/** 从「本机」以外切回本机时默认的智能体，与后端默认 processor 一致。 */
export const DEFAULT_LOCAL_AGENT = 'codex'

export interface ProcessorParts {
  location: Location | null
  agent: string | null
  pilot: string | null
}

/** processor 拆成两列；未设置、试点或未知值时对应位置为 null。 */
export function splitProcessor(processor: string | null | undefined): ProcessorParts {
  if (!processor) return { location: null, agent: null, pilot: null }
  if (PILOT_PROCESSORS.includes(processor)) return { location: null, agent: null, pilot: processor }
  if (processor === 'lingnet' || processor === 'device_agent') return { location: processor, agent: null, pilot: null }
  return { location: 'local', agent: processor, pilot: null }
}

/** 两列组合回 processor：本机取智能体（没有则用默认），转交直接是 lingnet / device_agent。 */
export function joinProcessor(location: Location, agent?: string | null): string {
  return location === 'local' ? agent || DEFAULT_LOCAL_AGENT : location
}

/** 后端当前接受的「在哪处理」选项：本机至少要有一个可用智能体。 */
export function locationChoices(allowed: string[]): Choice<Location>[] {
  return LOCATIONS.filter((c) => (c.value === 'local' ? localAgentChoices(allowed).length > 0 : allowed.includes(c.value)))
}

/** 后端当前接受的本机智能体。 */
export function localAgentChoices(allowed: string[]): Choice[] {
  return LOCAL_AGENTS.filter((c) => allowed.includes(c.value))
}

/** 试点只读标签。 */
export function pilotLabel(processor: string): string {
  return `未来社专用（${processor}）`
}

export const PILOT_HELP = '未来社的专用试点处理方式，只在该群使用，这里只读不改；需要调整请找维护者。'
export const REMOTE_AGENT_TEXT = '由对方设备选择'
