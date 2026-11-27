import type { AiAppDefinition } from '@/features/ai/aiAppState'

const APP_TREE_ORDER_STORAGE_KEY = 'codeyun_ai_config_app_tree_order'

export interface AppDefinitionGroup {
  key: string
  label: string
  children: AiAppDefinition[]
}

interface AppTreeOrderPayload {
  version: 1
  groups: string[]
  items: Record<string, string[]>
}

const FALLBACK_APP_GROUPS: Record<string, string> = {
  'note-taxonomy': '星图笔记',
  'codex-diary': '星图笔记',
  'codex-daily-summary': '开发工具',
  'note-sheet-clockin-link-detection': '考勤',
  'note-sheet-excel-import': '考勤',
  'ai-git-commit': '开发工具',
  'rime-lint': '文本工具',
  'fanxiu-pseudocode': '凡修',
  'attendance-precheck': '考勤',
}

const APP_GROUP_ORDER = ['星图笔记', '考勤', '开发工具', '文本工具', '凡修', '其他']

function resolveAppGroup(definition: AiAppDefinition) {
  return definition.group?.trim() || FALLBACK_APP_GROUPS[definition.id] || '其他'
}

export function loadAppTreeOrder(): AppTreeOrderPayload {
  if (typeof window === 'undefined') {
    return { version: 1, groups: [], items: {} }
  }
  try {
    const payload = JSON.parse(window.localStorage.getItem(APP_TREE_ORDER_STORAGE_KEY) || '{}') as Partial<AppTreeOrderPayload>
    const groups = Array.isArray(payload.groups)
      ? payload.groups.filter((item): item is string => typeof item === 'string' && !!item.trim())
      : []
    const rawItems = payload.items && typeof payload.items === 'object' ? payload.items : {}
    const items = Object.fromEntries(
      Object.entries(rawItems).map(([groupKey, ids]) => [
        groupKey,
        Array.isArray(ids)
          ? ids.filter((item): item is string => typeof item === 'string' && !!item.trim())
          : [],
      ]),
    )
    return { version: 1, groups, items }
  } catch {
    return { version: 1, groups: [], items: {} }
  }
}

export function saveAppTreeOrder(payload: AppTreeOrderPayload) {
  if (typeof window === 'undefined') {
    return
  }
  window.localStorage.setItem(APP_TREE_ORDER_STORAGE_KEY, JSON.stringify(payload))
}

export function buildAppTree(definitions: AiAppDefinition[], order: AppTreeOrderPayload): AppDefinitionGroup[] {
  const groupMap = new Map<string, AppDefinitionGroup>()
  for (const definition of definitions) {
    const groupLabel = resolveAppGroup(definition)
    const key = groupLabel
    if (!groupMap.has(key)) {
      groupMap.set(key, {
        key,
        label: groupLabel,
        children: [],
      })
    }
    groupMap.get(key)?.children.push(definition)
  }
  return Array.from(groupMap.values()).map(group => {
    const itemOrder = order.items[group.key] || []
    if (!itemOrder.length) {
      return group
    }
    const itemRanks = new Map(itemOrder.map((id, index) => [id, index]))
    return {
      ...group,
      children: [...group.children].sort((a, b) => {
        const rankA = itemRanks.get(a.id) ?? Number.MAX_SAFE_INTEGER
        const rankB = itemRanks.get(b.id) ?? Number.MAX_SAFE_INTEGER
        return rankA - rankB
      }),
    }
  }).sort((a, b) => {
    const savedOrderA = order.groups.indexOf(a.key)
    const savedOrderB = order.groups.indexOf(b.key)
    if (savedOrderA >= 0 || savedOrderB >= 0) {
      const rankA = savedOrderA >= 0 ? savedOrderA : Number.MAX_SAFE_INTEGER
      const rankB = savedOrderB >= 0 ? savedOrderB : Number.MAX_SAFE_INTEGER
      return rankA - rankB || a.label.localeCompare(b.label)
    }
    const orderA = APP_GROUP_ORDER.indexOf(a.label)
    const orderB = APP_GROUP_ORDER.indexOf(b.label)
    const rankA = orderA === -1 ? APP_GROUP_ORDER.length : orderA
    const rankB = orderB === -1 ? APP_GROUP_ORDER.length : orderB
    return rankA - rankB || a.label.localeCompare(b.label)
  })
}
