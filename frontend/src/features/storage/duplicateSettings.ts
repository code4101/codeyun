import type {
  DeviceDuplicateFilterRule, DeviceDuplicateRule, DeviceDuplicateSortMode, DeviceDuplicateSource,
} from '@/api/deviceFiles'

const storageKey = 'codeyun.storage.duplicateSettings.v1'
export const pageSize = 10
export const ruleFields = {
  size: '大小', name: '名称', extension: '扩展名', modified_at: '修改时间', sha256: 'SHA256',
} satisfies Record<DeviceDuplicateRule, string>
export const sortModes = { reclaimable: '可释放空间', file_size: '单文件大小', group_total: '整组大小' }
export const sources = { auto: '自动', everything: 'Everything', filesystem: '遍历' }
export const matches = { contains: '包含', prefix: '前缀', suffix: '后缀', equals: '等于', glob: 'glob' }

export interface DuplicateSettings {
  rules: DeviceDuplicateRule[]
  filterRules: DeviceDuplicateFilterRule[]
  minSizeMb: number
  sortMode: DeviceDuplicateSortMode
  source: DeviceDuplicateSource
}

export function defaults(): DeviceDuplicateFilterRule[] {
  return ['$Recycle.Bin', 'System Volume Information'].map(value =>
    ({ enabled: true, action: 'exclude', match: 'contains', value }))
}

export function normalizeMinimum(value: unknown) {
  const number = Number(value)
  return Number.isFinite(number) && number >= 0 ? Math.min(1048576, Math.floor(number)) : 100
}

function field<T extends string>(candidate: unknown, allowed: Record<T, string>, fallback: T): T {
  return typeof candidate === 'string' && Object.prototype.hasOwnProperty.call(allowed, candidate) ? candidate as T : fallback
}

export function readyFilters(filters: DeviceDuplicateFilterRule[]) {
  return filters.flatMap(filter => {
    const value = typeof filter?.value === 'string' ? filter.value.trim() : ''
    return value ? [{ enabled: filter.enabled !== false, action: filter.action === 'include' ? 'include' as const : 'exclude' as const,
      match: field(filter.match, matches, 'contains'), value }] : []
  }).slice(0, 50)
}

export function readDuplicateSettings(): DuplicateSettings {
  const initial: DuplicateSettings = {
    rules: ['size'], filterRules: defaults(), minSizeMb: 100, sortMode: 'reclaimable', source: 'auto',
  }
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (saved?.version !== 1) return initial
    const rules = Array.isArray(saved.rules) ? saved.rules.map((item: unknown) => field(item, ruleFields, 'size')) : []
    return {
      rules: [...new Set<DeviceDuplicateRule>(['size', ...rules])],
      filterRules: Array.isArray(saved.filterRules) ? readyFilters(saved.filterRules) : defaults(),
      minSizeMb: normalizeMinimum(saved.minSizeMb),
      sortMode: field(saved.sortMode, sortModes, 'reclaimable'), source: field(saved.source, sources, 'auto'),
    }
  } catch { return initial }
}

export function saveDuplicateSettings(settings: DuplicateSettings) {
  try { localStorage.setItem(storageKey, JSON.stringify({ version: 1, ...settings, filterRules: readyFilters(settings.filterRules) })) }
  catch { /* Settings remain available for this visit. */ }
}
