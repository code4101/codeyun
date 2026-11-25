import type { MystiaCatalogKind } from '@/api/mystia'

export type Row = Record<string, unknown>

export interface TabConfig {
  kind: MystiaCatalogKind
  label: string
  idLabel: string
  nameKey: string
  assetMode?: 'item' | 'image' | 'audio'
}

export interface TableColumn {
  key: string
  label: string
  className?: string
  sortKey?: string
  text: (row: Row) => string
}

export const tabs: TabConfig[] = [
  { kind: 'foods', label: '菜品', idLabel: '菜品ID', nameKey: 'name', assetMode: 'item' },
  { kind: 'ingredients', label: '食材', idLabel: '食材ID', nameKey: 'name', assetMode: 'item' },
  { kind: 'beverages', label: '饮品', idLabel: '饮品ID', nameKey: 'name', assetMode: 'item' },
  { kind: 'special_guests', label: '稀客', idLabel: '角色ID', nameKey: 'name' },
  { kind: 'guests', label: '普通客人', idLabel: '客人ID', nameKey: 'name' },
  { kind: 'locations', label: '地点', idLabel: '摊位ID', nameKey: 'name' },
  { kind: 'images', label: '图片素材', idLabel: '素材', nameKey: 'name', assetMode: 'image' },
  { kind: 'audio', label: '音频素材', idLabel: '音频', nameKey: 'name', assetMode: 'audio' },
]

export function rowTitle(row: Row, tab: TabConfig): string {
  return String(row[tab.nameKey] ?? row.name ?? row.food_name ?? row.string_id ?? row.id ?? row.path ?? '未命名')
}

export function rowKey(row: Row) {
  return String(row.id ?? row.path ?? row.name ?? '')
}

export function record(value: unknown): Row | undefined {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Row : undefined
}

export function assetUrl(value: unknown): string | undefined {
  const url = record(value)?.url
  return typeof url === 'string' && url ? url : undefined
}

export function itemIcon(row: Row) { return record(record(row.assets)?.icon) }
export function itemPlate(row: Row) { return record(record(row.assets)?.plate) }
export function cookerIcon(row: Row) {
  return record(record(row.assets)?.cooker) ?? record(record(record(row.cooker)?.assets)?.icon)
}

export function previewImage(row: Row, tab: TabConfig) {
  return tab.assetMode === 'image' ? row : itemIcon(row) ?? itemPlate(row)
}

function compactList(value: unknown): string {
  if (!Array.isArray(value)) return ''
  return value.map((item) => {
    if (item && typeof item === 'object' && 'name' in item) return String(item.name)
    return String(item)
  }).join('、')
}

export function normalizeDisplayText(value: unknown): string {
  if (value === null || value === undefined) return ''
  return String(value).replace(/\\r\\n|\\n|\\r/g, '\n')
}

function formatBytes(value: unknown): string {
  const bytes = Number(value)
  if (!Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes < 1024) return `${bytes} B`
  const units = ['KB', 'MB', 'GB']
  let size = bytes / 1024
  let unitIndex = 0
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024
    unitIndex += 1
  }
  const precision = size >= 10 ? 1 : 2
  return `${Number(size.toFixed(precision))} ${units[unitIndex]}`
}

function formatMultiplier(value: unknown): string {
  const numberValue = Number(value)
  if (!Number.isFinite(numberValue)) return ''
  return numberValue.toFixed(2)
}

export function formatProbability(value: unknown): string {
  const numberValue = Number(value)
  if (!Number.isFinite(numberValue)) return ''
  return `${Math.round(numberValue * 100)}%`
}

function formatRange(value: unknown): string {
  if (!value || typeof value !== 'object') return ''
  const range = value as Row
  if (range.min === undefined && range.max === undefined) return ''
  return `${range.min ?? ''} - ${range.max ?? ''}`
}

function formatLocationList(value: unknown): string {
  if (!Array.isArray(value)) return ''
  return value.map((item) => {
    if (!item || typeof item !== 'object') return String(item)
    const row = item as Row
    const probability = row.probability !== undefined ? ` ${formatProbability(row.probability)}` : ''
    return `${row.name ?? row.map_label ?? row.id}${probability}`
  }).join('、')
}

function compactSpawnList(value: unknown): string {
  if (!Array.isArray(value)) return ''
  return value
    .slice(0, 8)
    .map((item) => {
      if (item && typeof item === 'object' && 'name' in item) {
        const probability = 'probability' in item ? ` ${formatProbability((item as Row).probability)}` : ''
        return `${String((item as Row).name)}${probability}`
      }
      return String(item)
    })
    .join('、') + (value.length > 8 ? ` 等${value.length}项` : '')
}

function compactSpells(value: unknown): string {
  if (!Array.isArray(value)) return ''
  return value
    .slice(0, 3)
    .map((item) => {
      if (!item || typeof item !== 'object') return String(item)
      const row = item as Row
      return `${row.type_label ?? ''}${row.name ? `：${row.name}` : ''}`
    })
    .join('、') + (value.length > 3 ? ` 等${value.length}项` : '')
}

function hasRecipe(row: Row): boolean {
  return row.has_recipe !== false && (row.cook_time !== undefined || Array.isArray(row.ingredients))
}

export function tableColumns(tab: TabConfig): TableColumn[] {
  const baseColumns: TableColumn[] = [
    { key: 'id', label: tab.idLabel, className: 'mono', text: (row) => String(row.id ?? row.path ?? '') },
    { key: 'name', label: '名称', className: 'name-cell', text: row => rowTitle(row, tab) },
  ]
  if (tab.kind === 'foods') {
    return [
      ...baseColumns,
      { key: 'level', label: '等级', className: 'mono', text: (row) => row.level ? `Lv${row.level}` : '' },
      { key: 'base_value', label: '基础售价', className: 'mono', text: (row) => String(row.base_value ?? '') },
      { key: 'tags', label: '标签', className: 'tag-cell', text: (row) => compactList(row.effective_tags ?? row.tags) },
      { key: 'ban_tags', label: '负面标签', className: 'tag-cell', text: (row) => compactList(row.ban_tags) },
      { key: 'cook_time', label: '烹饪时间(秒)', className: 'mono', text: (row) => hasRecipe(row) ? String(row.cook_time ?? '') : '无菜谱' },
      { key: 'ingredients', label: '食材', className: 'tag-cell', text: (row) => compactList(row.ingredients) },
      { key: 'cooker_name', label: '厨具', text: (row) => String(row.cooker_name ?? '') },
    ]
  }
  if (tab.kind === 'ingredients') {
    return [
      ...baseColumns,
      { key: 'tags', label: '标签', className: 'tag-cell', text: (row) => compactList(row.tags) },
      { key: 'base_value', label: '基础价值', className: 'mono', text: (row) => String(row.base_value ?? '') },
    ]
  }
  if (tab.kind === 'beverages') {
    return [
      ...baseColumns,
      { key: 'tags', label: '标签', className: 'tag-cell', text: (row) => compactList(row.tags) },
      { key: 'base_value', label: '基础售价', className: 'mono', text: (row) => String(row.base_value ?? '') },
    ]
  }
  if (tab.kind === 'images') {
    return [
      ...baseColumns,
      { key: 'size', label: '尺寸', className: 'mono', text: (row) => `${row.width ?? ''}x${row.height ?? ''}` },
      { key: 'kind', label: '分类', text: (row) => String(row.kind ?? '') },
    ]
  }
  if (tab.kind === 'audio') {
    return [
      ...baseColumns,
      { key: 'format', label: '格式', className: 'mono', text: (row) => String(row.format ?? '') },
      { key: 'bytes', label: '大小', className: 'mono', sortKey: 'bytes', text: (row) => formatBytes(row.bytes) },
      { key: 'group', label: '分组', text: (row) => String(row.group ?? '') },
    ]
  }
  if (tab.kind === 'locations') {
    return [
      ...baseColumns,
      { key: 'map_label', label: '区域', text: (row) => String(row.map_label ?? '') },
      { key: 'shop_level', label: '等级', className: 'mono', text: (row) => row.shop_level ? `Lv${row.shop_level}` : '' },
      { key: 'variant', label: '配置', text: (row) => [row.variant_label, row.variant_summary].filter(Boolean).join('：') },
      { key: 'normal_guests', label: '普通客人', className: 'tag-cell', text: (row) => compactSpawnList(row.normal_guests) },
      { key: 'special_guests', label: '稀客', className: 'tag-cell', text: (row) => compactSpawnList(row.special_guests) },
    ]
  }
  if (tab.kind === 'special_guests') {
    return [
      ...baseColumns,
      { key: 'tags', label: '偏好标签', className: 'tag-cell', text: (row) => compactList(row.like_food_tags) },
      { key: 'spells', label: '符卡', className: 'tag-cell', text: (row) => compactSpells(row.spells) },
    ]
  }
  return [
    ...baseColumns,
    { key: 'tags', label: '偏好标签', className: 'tag-cell', text: (row) => compactList(row.like_food_tags) },
    { key: 'value', label: '资金倍率', className: 'mono', text: (row) => formatMultiplier(row.fund_multiplier) },
  ]
}

export function imagePreviewStyle(image: Row | undefined) {
  const width = Number(image?.width ?? 0)
  const height = Number(image?.height ?? 0)
  if (!width || !height) return {}
  const maxSmallSide = Math.max(width, height)
  const scale = maxSmallSide <= 32 ? 4 : maxSmallSide <= 96 ? 3 : maxSmallSide <= 160 ? 2 : 1
  return {
    width: `${Math.min(width * scale, 640)}px`,
    height: `${Math.min(height * scale, 520)}px`,
  }
}

export function detailEntries(row: Row | null, kind: MystiaCatalogKind) {
  if (!row) return []
  const hidden = new Set(['id', 'name', 'food_name', 'description', 'description_parts', 'assets', 'url', 'cooker', 'normal_guests', 'special_guests', 'spells', 'conversations', 'evaluations', 'requests', 'food_tag_requests', 'beverage_tag_requests'])
  return Object.entries(row)
    .filter(([key, value]) => !hidden.has(key) && value !== null && value !== undefined && value !== '')
    .map(([key, value]) => [fieldLabel(key, kind), formatDetailValue(key, value)] as const)
    .filter(([, value]) => value !== '')
}

function formatDetailValue(key: string, value: unknown): string {
  if (key === 'bytes') return formatBytes(value)
  if (key === 'fund_multiplier') return formatMultiplier(value)
  if (key === 'probability') return formatProbability(value)
  if (key.endsWith('_range') || key.endsWith('_interval')) return formatRange(value)
  if (key === 'locations') return formatLocationList(value)
  if (typeof value === 'string') return normalizeDisplayText(value)
  return Array.isArray(value) ? compactList(value) : typeof value === 'object' ? JSON.stringify(value) : String(value)
}

export function fieldLabel(key: string, kind: MystiaCatalogKind): string {
  const labels: Record<string, string> = {
    level: '等级',
    base_value: kind === 'ingredients' ? '基础价值' : '基础售价',
    food_base_value: '菜品基础售价',
    cook_time: '烹饪时间',
    fund_multiplier: '资金倍率',
    locations: '出现地点',
    conversations: '闲聊台词',
    evaluations: '评价台词',
    requests: '好感请求',
    food_tag_requests: '菜品点单请求',
    beverage_tag_requests: '饮品点单请求',
    tag_ids: '标签ID',
    tags: '标签',
    effective_tag_ids: '有效标签ID',
    effective_tags: '有效标签',
    ban_tag_ids: '排除标签ID',
    ban_tags: '负面标签',
    is_collab: '联动',
    ingredients: '食材',
    cooker_type: '厨具类型',
    cooker_name: '厨具',
    has_recipe: '有菜谱',
    recipe_id: '菜谱ID',
    food_tags: '菜品标签',
    evaluation: '评价',
    like_food_tag_ids: '偏好菜品标签ID',
    like_food_tags: '偏好菜品标签',
    like_beverage_tag_ids: '偏好饮品标签ID',
    like_beverage_tags: '偏好饮品标签',
    is_child: '儿童',
    kind: '分类',
    group: '分组',
    bytes: '大小',
    format: '格式',
    map_name: '地图标识',
    map_label: '区域',
    shop_level: '店铺等级',
    variant_index: '配置序号',
    variant_count: '同地点配置数',
    variant_label: '配置',
    variant_summary: '配置差异',
    base_fund_range: '基础资金范围',
    normal_guest_span_interval: '普通客人间隔',
    spawn_passerby_guest: '生成路人',
    passerby_guest_span_interval: '路人间隔',
    normal_guest_pool_weight: '普通客人权重总和',
    special_guest_gacha_interval: '稀客抽取间隔',
    guest_table_count: '客桌数量',
    cook_table_count: '厨台数量',
    music_package_index: '音乐包',
    music_package_override: '覆盖音乐包',
    width: '宽',
    height: '高',
    path: '路径',
    bundle: 'bundle',
    exbad: '很差',
    bad: '较差',
    norm: '普通',
    good: '满意',
    exgood: '极好',
    lackmoneyangry: '钱不够(生气)',
    lackmoneynormal: '钱不够',
    repell: '被驱赶',
    seenRepell: '目击驱赶',
  }
  return labels[key] ?? key
}

export function requestWeightLabel(value: unknown): string {
  const weight = Number(value)
  if (!Number.isFinite(weight) || weight === 1) return ''
  return `x${weight}`
}

export function requestRows(value: unknown, requireLine = false): Row[] {
  if (!Array.isArray(value)) return []
  return value.filter((item) => {
    if (!item || typeof item !== 'object') return false
    return !requireLine || Boolean(normalizeDisplayText(item.line).trim())
  }) as Row[]
}


