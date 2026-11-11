/** 机制分数与背景数据分别维护；未知值始终保留-1。维度由各大类数据给出。 */
import type { Assessment, Company, ExchangeRates, PlatformSystem } from './types'

/** 'average'、'name' 或维度 key。 */
export type SortKey = string
export type SortDirection = 'asc' | 'desc'

export const assessmentScore = (assessment: Assessment): number => assessment.score ?? assessment.grade

/** 保留公司原币事实，只在展示层用同日央行汇率交叉折算美元。 */
export function usdValuation(company: Company, exchange?: ExchangeRates) {
  const amount = company.valuation_amount, currency = company.valuation_currency
  const quote = currency ? exchange?.quotes?.[currency] : undefined, usdQuote = exchange?.quotes?.USD
  if (!exchange || amount === undefined || !Number.isFinite(amount) || !quote || !usdQuote) return null
  const rate = quote / usdQuote, usd = amount * rate
  return {
    amount: usd,
    text: `约${(usd / 1e8).toFixed(2)}亿美元`,
    detail: `原币金额：${amount.toLocaleString('en-US')} ${currency}\n参考汇率：1 ${currency} = ${rate.toFixed(6)} USD；${exchange.date}，${exchange.provider}\n折算方法：原币金额 × 原币兑加元 ÷ 美元兑加元\n汇率来源：${exchange.source}`,
  }
}

const EMPTY_TEXTS = ['', '—', '–', '-', '-1']

export const isBlank = (value: unknown): boolean => value == null || EMPTY_TEXTS.includes(String(value).trim())

/** 公司卡片的简要条目：独立公司不写归属，空值跳过，估值折算美元并附口径与来源。 */
export function companyBrief(company: Company, exchange?: ExchangeRates) {
  return (company.card || []).flatMap(item => {
    if (item.field === 'parent_background' && ['独立公司', '独立上市公司'].includes(String(item.text))) return []
    const converted = item.field === 'valuation' ? usdValuation(company, exchange) : null
    const text = converted?.text || item.text
    if (isBlank(text)) return []
    const source = company.sources[item.source_index]
    const date = item.field === 'valuation' ? company.valuation_date : item.field === 'employees' ? company.employees_date : ''
    return [{
      field: item.field,
      label: item.label,
      text,
      href: source ? safeHref(source.url) : undefined,
      title: [company[item.field], date && `统计日期 / 口径：${date}`, converted?.detail, source && `来源：${source.title}`]
        .filter(Boolean).join('\n'),
    }]
  })
}

export function rank(value: number, values: number[]): number {
  return value === -1 ? -1 : 1 + values.filter(v => v !== -1 && v > value).length
}

export function knownScores(system: PlatformSystem): number[] {
  return Object.values(system.assessments).map(assessmentScore).filter(value => value !== -1)
}

export function averageScore(system: PlatformSystem): number {
  const known = knownScores(system)
  return known.length ? known.reduce((sum, value) => sum + Math.round(value * 10), 0) / (10 * known.length) : -1
}

export function sortSystems<T extends PlatformSystem>(systems: T[], key: SortKey = 'average', direction: SortDirection = 'desc'): T[] {
  const value = (s: T): number | string =>
    key === 'average' ? averageScore(s) : key === 'name' ? s.name : assessmentScore(s.assessments[key]!)
  const sign = direction === 'asc' ? 1 : -1
  // 未知项始终置后；排序仅改变展示顺序，名次仍由完整数据计算。
  return [...systems].sort((a, b) => {
    const av = value(a), bv = value(b), au = av === -1 || av === '', bu = bv === -1 || bv === ''
    if (au !== bu) return au ? 1 : -1
    if (au) return 0
    return sign * (typeof av === 'string' ? av.localeCompare(bv as string, 'zh-CN') : av - (bv as number))
  })
}

const ALIASES: Record<string, string[]> = {
  'Crosby + micro1': ['Crosby', 'micro1'],
  'TELUS Digital': ['TELUS Digital / AI Community'],
  'Xpert / CoreXpert（ByteDance）': ['ByteDance Xpert / CoreXpert'],
  'Sapien': ['Sapien / sapien.io'],
  'Handshake AI': ['Handshake / Handshake AI'],
  'Labelbox + Alignerr': ['Labelbox / Alignerr'],
}

export function companiesFor(system: PlatformSystem, background: Company[] = []): Company[] {
  const names = system.companies || ALIASES[system.name] || [system.name]
  return background.filter(company => names.includes(company.name))
}

export function safeHref(url: string | undefined): string | undefined {
  if (!url) return undefined
  try {
    const u = new URL(url, location.href)
    return ['https:', 'http:'].includes(u.protocol) ? u.href : undefined
  } catch {
    return undefined
  }
}
