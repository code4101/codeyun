import type { ResourceNode } from '@/components/resource-explorer/resourceTree'

export interface DesktopChat {
  id: string
  title: string
  cwd?: string
  hostId?: string
  kind?: string
  status?: string
}

export interface DesktopProject {
  projectId: string
  label: string
  path?: string
  hostId?: string
}

export interface DesktopAttachment {
  name: string
  path?: string
  imageUrl?: string | null
}

export interface DesktopItem {
  id?: string
  type: string
  text?: string
  phase?: string
  displayText?: string
  attachments?: DesktopAttachment[]
  content?: { type: string; text: string }[]
  command?: string
  status?: string
}

export interface DesktopTurn {
  id: string
  status: string
  items: DesktopItem[]
  durationMs?: number | null
}

export interface DesktopDetail {
  thread: { id: string; title: string; cwd?: string; status?: { type: string } }
  turns: DesktopTurn[]
  page?: { hasMore: boolean; nextCursor?: string }
}

export function workbenchProjects(chats: DesktopChat[], projects: DesktopProject[], search: string, collapsed: Set<string>) {
  const normalized = search.toLowerCase()
  const groups = new Map<string, { project?: DesktopProject; chats: DesktopChat[] }>()
  const projectsByPath = new Map(projects.flatMap(project => project.path ? [[pathKey(project.path), project] as const] : []))
  for (const project of projects) {
    if (project.path && project.label.toLowerCase().includes(normalized)) groups.set(project.path, { project, chats: [] })
  }
  for (const chat of chats) {
    if (!`${chat.title} ${chat.cwd ?? ''}`.toLowerCase().includes(normalized)) continue
    const project = chat.cwd ? projectsByPath.get(pathKey(chat.cwd)) : undefined
    const path = project?.path || chat.cwd || '其他聊天'
    const group = groups.get(path) ?? { project, chats: [] }
    group.chats.push(chat)
    groups.set(path, group)
  }
  const projectIds = new Map<string, string>()
  const nodes: ResourceNode[] = Array.from(groups, ([path, { project, chats }]) => {
    const id = `project:${path}`
    if (project) projectIds.set(id, project.projectId)
    return {
      id, name: path.split(/[\\/]/).filter(Boolean).pop() || path,
      kind: 'directory', compact: false, expanded: !collapsed.has(id),
      children: chats.map(chat => ({ id: chat.id, name: chat.title, kind: 'file' })),
    }
  })
  return { nodes, projectIds }
}

function pathKey(path: string) {
  return path.replace(/\\/g, '/').replace(/\/$/, '').toLowerCase()
}

/** Desktop returns newest first. Refresh the front page without dropping history already opened in this view. */
export function mergeDesktopDetail(previous: DesktopDetail | undefined, data: DesktopDetail, older: boolean): DesktopDetail {
  const base = older ? previous?.turns ?? [] : data.turns
  const extra = older ? data.turns : previous?.turns ?? []
  const seen = new Set(base.map(turn => turn.id))
  return {
    ...data,
    turns: [...base, ...extra.filter(turn => !seen.has(turn.id))],
    page: older || !previous ? data.page : previous.page,
  }
}

export function desktopError(error: unknown) {
  const detail = (error as { response?: { data?: { detail?: unknown } } } | null)?.response?.data?.detail
  return typeof detail === 'string' ? detail : error instanceof Error ? error.message : String(error)
}

export function desktopState(value?: string) {
  const labels: Record<string, string> = {
    active: '运行中', idle: '空闲', completed: '已完成', inProgress: '运行中', interrupted: '已中断', failed: '失败',
  }
  return value ? labels[value] || value : '就绪'
}

export function desktopToolLabel(type: string) {
  const labels: Record<string, string> = {
    commandExecution: '命令执行', mcpToolCall: '工具调用', fileChange: '文件修改', webSearch: '网页搜索',
  }
  return labels[type] || type
}
