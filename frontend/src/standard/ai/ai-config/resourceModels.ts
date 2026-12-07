import { RESOURCE_MODEL_ALIASES } from '@/lib/lingnet/modelAliases'

export interface ResourceChannel {
  providerId: string
  label: string
  available: boolean
}

export interface ResourceRow {
  key: string
  label: string
  channels: ResourceChannel[]
}

interface ResourceSortableRow extends ResourceRow {
  sortBase: string
  isSnapshot: boolean
}

export interface ResourceGroup {
  vendor: string
  /** 显示中的行 */
  rows: ResourceRow[]
  /** 该厂家全部模型（含已隐藏），供齿轮勾选清单使用 */
  allRows: ResourceRow[]
}

const RESOURCE_VENDOR_RULES: Array<[RegExp, string]> = [
  [/^claude/, 'Anthropic'],
  [/^(gpt|o[134](?![a-z])|codex)/, 'OpenAI'],
  [/^gemini/, 'Google'],
  [/^(qwen|qwq)/, '阿里 Qwen'],
  [/^deepseek/, 'DeepSeek'],
  [/^glm/, '智谱 GLM'],
  [/^kimi/, '月之暗面 Kimi'],
  [/^minimax/, 'MiniMax'],
  [/^grok/, 'xAI'],
  [/^mimo/, '小米 MiMo'],
  [/^(hy(?![a-z])|hunyuan)/, '腾讯混元'],
  [/^longcat/, '美团 LongCat'],
  [/^step/, '阶跃星辰'],
  [/^mistral/, 'Mistral'],
  [/^nemotron/, 'NVIDIA'],
]
const RESOURCE_OTHER_VENDOR = '其他'
// 固定排在最前的厂家，其余按模型数排序，「其他」最后
const RESOURCE_PINNED_VENDORS = ['Anthropic', 'OpenAI', 'DeepSeek', '阿里 Qwen']
// 日期快照后缀：-0902 / -2507 / -20251001 / -2025-04-14 / @20251001；快照各自成行，只用于排在主型号之后
const RESOURCE_SNAPSHOT_PATTERN = /[-_@](\d{8}|\d{4}-\d{2}-\d{2}|\d{4})$/
const resourceNameCollator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })

function resolveResourceVendor(name: string) {
  return RESOURCE_VENDOR_RULES.find(([pattern]) => pattern.test(name))?.[1] || RESOURCE_OTHER_VENDOR
}

// 只归并 OpenRouter 式厂家前缀（anthropic/claude-opus-4.6）与点/横线写法差异（4.6 与 4-6）
// 同一模型在不同渠道的叫法，归并到较规范的 id（DS 渠道的 deepseek-flash 即 OpenCode Go 的 deepseek-v4.1-flash）

function parseResourceModel(rawName: string) {
  const plainName = rawName.trim().toLowerCase().replace(/^.*\//, '')
  const alias = RESOURCE_MODEL_ALIASES[plainName]
  const name = typeof alias === 'string' && alias ? alias : plainName
  const match = name.match(RESOURCE_SNAPSHOT_PATTERN)
  return {
    base: name,
    key: name.replace(/[._-]+/g, '-'),
    sortBase: match?.index ? name.slice(0, match.index) : name,
    isSnapshot: Boolean(match?.index),
  }
}

function toResourceSortName(name: string) {
  // claude-opus-4-6 与 claude-opus-4.6 按同一版本号排序
  return name.replace(/(\d)[-_](?=\d)/g, '$1.')
}

// 聚合表渠道列用短名：内置来源按 id 取约定简称，其余去掉「 · 后缀」只留主名
const PROVIDER_SHORT_LABELS: Record<string, string> = {
  cc: 'CC',
  ds: 'DeepSeek',
  'codex-cli': 'Codex',
  'custom-opencode-go': 'opencode',
}

function getProviderShortLabel(provider: { id: string, label: string }) {
  return PROVIDER_SHORT_LABELS[provider.id] || provider.label.split(' · ')[0].trim() || provider.label
}

export interface CatalogProvider {
  id: string
  label: string
  models: string[]
  disabled: boolean
  available: boolean
}

export function sortVisibleProviders<T extends { id: string }>(providers: T[], hidden: string[], order: string[]) {
  const hiddenIds = new Set(hidden)
  const rank = new Map(order.map((id, index) => [id, index]))
  return providers.filter(provider => !hiddenIds.has(provider.id))
    .sort((left, right) => (rank.get(left.id) ?? Infinity) - (rank.get(right.id) ?? Infinity))
}

export function buildResourceGroups(
  providers: CatalogProvider[], hiddenModels: string[], priority: Record<string, string[]>,
): ResourceGroup[] {
  const rowMap = new Map<string, { label: string, sortBase: string, isSnapshot: boolean, channels: Map<string, ResourceChannel> }>()
  for (const provider of providers) {
    if (provider.disabled) continue
    for (const modelName of provider.models) {
      const parsed = parseResourceModel(String(modelName || ''))
      if (!parsed.base) {
        continue
      }
      let row = rowMap.get(parsed.key)
      if (!row) {
        row = { label: parsed.base, sortBase: parsed.sortBase, isSnapshot: parsed.isSnapshot, channels: new Map() }
        rowMap.set(parsed.key, row)
      } else if (!/\d\.\d/.test(row.label) && /\d\.\d/.test(parsed.base)) {
        // 同一型号优先显示带点的版本写法
        row.label = parsed.base
        row.sortBase = parsed.sortBase
      }
      let channel = row.channels.get(provider.id)
      if (!channel) {
        channel = { providerId: provider.id, label: getProviderShortLabel(provider), available: provider.available }
        row.channels.set(provider.id, channel)
      }
    }
  }
  const groupMap = new Map<string, ResourceSortableRow[]>()
  for (const [key, row] of rowMap) {
    const vendor = resolveResourceVendor(row.label)
    if (!groupMap.has(vendor)) {
      groupMap.set(vendor, [])
    }
    groupMap.get(vendor)?.push({
      key,
      label: row.label,
      sortBase: row.sortBase,
      isSnapshot: row.isSnapshot,
      channels: orderModelChannels(Array.from(row.channels.values()), priority[key]),
    })
  }
  const hiddenKeys = new Set(hiddenModels)
  return Array.from(groupMap.entries())
    .map(([vendor, rows]) => {
      const allRows = rows.sort((a, b) => (
        resourceNameCollator.compare(toResourceSortName(b.sortBase), toResourceSortName(a.sortBase))
        || Number(a.isSnapshot) - Number(b.isSnapshot)
        || resourceNameCollator.compare(toResourceSortName(b.label), toResourceSortName(a.label))
      ))
      return { vendor, allRows, rows: allRows.filter(row => !hiddenKeys.has(row.key)) }
    })
    .sort((a, b) => {
      const aOther = a.vendor === RESOURCE_OTHER_VENDOR
      const bOther = b.vendor === RESOURCE_OTHER_VENDOR
      if (aOther !== bOther) {
        return aOther ? 1 : -1
      }
      const aPinned = RESOURCE_PINNED_VENDORS.indexOf(a.vendor)
      const bPinned = RESOURCE_PINNED_VENDORS.indexOf(b.vendor)
      if (aPinned >= 0 || bPinned >= 0) {
        return (aPinned >= 0 ? aPinned : RESOURCE_PINNED_VENDORS.length) - (bPinned >= 0 ? bPinned : RESOURCE_PINNED_VENDORS.length)
      }
      // 按全部模型数排序，隐藏后厂家顺序不跳动
      return b.allRows.length - a.allRows.length
    })
}

function orderModelChannels(channels: ResourceChannel[], saved: string[] | undefined) {
  if (!Array.isArray(saved) || !saved.length) return channels
  const rank = new Map(saved.map((id, index) => [id, index]))
  return channels.sort((a, b) => (rank.get(a.providerId) ?? Infinity) - (rank.get(b.providerId) ?? Infinity))
}
