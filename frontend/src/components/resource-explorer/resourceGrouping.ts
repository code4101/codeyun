import type { ResourceNode } from './resourceTree'

export interface ResourceBucket {
  key: string
  label: string
  order?: number
}

export type ResourceGroupPath = readonly (readonly [level: string, bucket: string | null])[]
export type ResourceSortOrder = 'asc' | 'desc'

export interface ResourceGroupingLevel<Item> {
  id: string
  label: string
  available?: (path: ResourceGroupPath) => boolean
  missingLabel?: string
  buckets: (item: Item) => readonly ResourceBucket[]
}

export function groupingOptions<Item>(levels: readonly ResourceGroupingLevel<Item>[], path: ResourceGroupPath) {
  return levels.filter(level => !path.some(([id]) => id === level.id) && (level.available?.(path) ?? true))
}

export function groupingKey(scope: string | null, path: ResourceGroupPath) {
  return JSON.stringify([scope, ...path])
}

export function groupResourceNodes<Item>(items: readonly Item[], options: {
  scope: string | null
  levels: readonly ResourceGroupingLevel<Item>[]
  viewAt: (path: ResourceGroupPath) => string
  orderAt?: (path: ResourceGroupPath) => ResourceSortOrder
  toNode: (item: Item) => ResourceNode
  query: string
  matches: (item: Item, query: string) => boolean
  isExpanded: (id: string) => boolean
  compare?: (first: Item, second: Item, order: ResourceSortOrder) => number
  onGroup?: (id: string, path: ResourceGroupPath) => void
}): ResourceNode[] {
  const { scope, levels, viewAt, orderAt, toNode, query, matches, isExpanded, compare, onGroup } = options
  function build(rows: readonly Item[], path: ResourceGroupPath, showAll: boolean): ResourceNode[] {
    const selected = viewAt(path)
    const order = orderAt?.(path) ?? 'asc'
    const direction = order === 'desc' ? -1 : 1
    const level = groupingOptions(levels, path).find(option => option.id === selected)
    if (!level) {
      const visible = rows.filter(item => showAll || matches(item, query))
      if (compare) visible.sort((first, second) => compare(first, second, order))
      return visible.map(item => {
        const node = toNode(item)
        return path.length ? { ...node, resourceId: node.id, id: `__grouped-resource__:${JSON.stringify([scope, path, node.id])}` } : node
      })
    }
    const buckets = new Map<string | null, { bucket: ResourceBucket | null; rows: Item[] }>()
    for (const item of rows) {
      const choices = level.buckets(item)
      const seen = new Set<string | null>()
      for (const bucket of choices.length ? choices : [null]) {
        const key = bucket?.key ?? null
        if (seen.has(key)) continue
        seen.add(key)
        const entry = buckets.get(key) ?? { bucket, rows: [] }
        entry.rows.push(item)
        buckets.set(key, entry)
      }
    }
    return [...buckets.values()].sort((first, second) => Number(!first.bucket) - Number(!second.bucket)
      || direction * ((first.bucket?.order ?? 0) - (second.bucket?.order ?? 0)
        || (first.bucket?.label ?? '').localeCompare(second.bucket?.label ?? '', 'zh-CN', { numeric: true })))
      .flatMap(({ bucket, rows }): ResourceNode[] => {
        const name = bucket?.label ?? level.missingLabel ?? '未分组'
        const nextPath: ResourceGroupPath = [...path, [level.id, bucket?.key ?? null]]
        const id = `__resource-group__:${groupingKey(scope, nextPath)}`
        const children = build(rows, nextPath, showAll || name.toLowerCase().includes(query))
        if (!children.length) return []
        onGroup?.(id, nextPath)
        return [{ id, name, children, kind: 'directory', virtual: 'group', compact: false, expanded: isExpanded(id) }]
      })
  }
  return build(items, [], !query)
}

export function calendarGroupingLevels<Item>(timestamp: (item: Item) => number | null | undefined, timeZone: string) {
  const format = new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: 'numeric' })
  const level = (part: 'year' | 'month', suffix: string): ResourceGroupingLevel<Item> => ({
    id: part,
    label: `按${suffix}`,
    missingLabel: '日期未知',
    buckets(item) {
      const seconds = timestamp(item)
      if (seconds == null || seconds <= 0 || !Number.isFinite(seconds)) return []
      const date = new Date(seconds * 1000)
      if (!Number.isFinite(date.getTime())) return []
      const value = Number(format.formatToParts(date).find(token => token.type === part)?.value)
      if (!Number.isInteger(value)) return []
      const key = String(value).padStart(part === 'month' ? 2 : 4, '0')
      return [{ key, label: `${key} ${suffix}`, order: value }]
    },
  })
  return {
    year: level('year', '年'),
    month: { ...level('month', '月'), available: (path: ResourceGroupPath) => path.some(([id, key]) => id === 'year' && key !== null) },
  }
}
