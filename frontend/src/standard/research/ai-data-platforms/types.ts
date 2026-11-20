/** AI 数据平台全景数据；结构与 backend/standard/data_platform/data/ai_data_platforms.json 一致，专家大类由后端从 product_research.json 并入。各大类沿用同一结构、维度自定。 */

export interface Dimension { key: string; name: string; description: string }

export interface Assessment {
  /** 1-5 档位；未知为 -1。 */
  grade: number
  score?: number
  strengths?: string[]
  /** 与 strengths 一一对应的总结短标签；对应不上为 null。 */
  strength_tags?: (string | null)[]
  source?: string
  score_basis?: string
  evidence_scope?: string
}

export interface PlatformSystem {
  name: string
  /** 键为维度 key。 */
  assessments: Record<string, Assessment>
  category?: string
  /** 所属大类内分组的 key（如具身的采集范式）。 */
  group?: string
  /** 对应 background 中的公司名称；缺省按平台名与别名匹配。 */
  companies?: string[]
  /** 评比对象自身的事实卡（如数据集的发布方、许可、规模）；有则代替公司背景。 */
  facts?: SystemFact[]
  listing_source?: string
  evidence_scope?: string
}

export interface SystemFact { label: string; text: string; source?: string }

export interface CompanySource { url: string; title: string; date?: string; supports?: string }

export interface CompanyCardItem { label: string; text: string | null; source_index: number; field: string }

export interface Company {
  name: string
  parent_background: string
  founded_date?: string
  founding?: string
  valuation: string
  valuation_kind: string
  valuation_date: string
  valuation_amount?: number
  valuation_currency?: string
  funding: string
  employees: string
  employees_date: string
  expert_network: string
  scale: string
  limitations: string
  sources: CompanySource[]
  card?: CompanyCardItem[]
  [field: string]: unknown
}

export interface ExchangeRates {
  date: string
  provider: string
  source: string
  quotes: Record<string, number>
}

/** 平台的产品效果图或讲解视频；source 为图片所在页面。 */
export interface MediaItem {
  type: 'image' | 'video'
  url: string
  title: string
  source?: string
  author?: string
  date?: string
  note?: string
}

/** 键为平台名。 */
export type PlatformMedia = Record<string, MediaItem[]>

/** 一组用同一套维度比较的平台。 */
export interface ComparisonData {
  as_of: string
  dimensions: Dimension[]
  systems: PlatformSystem[]
  background?: Company[]
  scoring: { method: string; [key: string]: unknown }
  exchange_rates?: ExchangeRates
  dimension_summary?: Record<string, string[]>
  media?: PlatformMedia
  /** 键为平台名，值为 public 下的 logo 路径。 */
  logos?: Record<string, string>
}

export interface ClassGroup { key: string; name: string; description: string }

/** 一个评分大类：维度按该类平台的关键能力单独设计，类内用同一套维度比较。 */
export interface PlatformClass {
  key: string
  name: string
  description: string
  dimensions: Dimension[]
  dimension_summary?: Record<string, string[]>
  /** 类内分组；有分组时每个平台都标 group。 */
  groups?: ClassGroup[]
  systems: PlatformSystem[]
}

export interface AiDataPlatformsData {
  as_of: string
  scope: string
  scoring: ComparisonData['scoring']
  classes: PlatformClass[]
  /** 公司背景，由后端合并两份数据。 */
  background: Company[]
  exchange_rates?: ExchangeRates
  media?: PlatformMedia
  /** 键为平台名，值为 public 下的 logo 路径。 */
  logos?: Record<string, string>
}
