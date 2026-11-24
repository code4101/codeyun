import { compatibilityRoutes } from './compatibilityRoutes'
import { compatibilityHref, compatibilityPattern, resolveCompatibilityTarget } from './resolveCompatibility'

export interface UrlCompatibilityRule {
  from: string
  to: string
  kind: string
  source: string
  detail: string
}

/** Read the same compatibility rules used to resolve actual requests. */
export function collectUrlCompatibility(): UrlCompatibilityRule[] {
  return compatibilityRoutes.flatMap(rule => {
    const from = compatibilityPattern(rule)
    const to = compatibilityHref(resolveCompatibilityTarget(rule, { path: from, query: {}, hash: '' }))
    const source = 'TypeScript 路由清单'
    const detail = rule.standalone ? '去掉 standalone 前缀，保留查询参数和锚点，未指定展示层级时使用 ui=1。'
      : rule.prefix ? '替换路径前缀，保留路径后缀、查询参数和锚点。'
        : '保留查询参数和锚点。目标地址指定了同名参数或锚点时，以目标为准。'
    return [
      { from, to, kind: rule.prefix ? '路径模式跳转' : '页面跳转', source, detail },
      ...(rule.aliases ?? []).map(alias => ({ from: alias, to, kind: '路由别名', source, detail: `使用 ${from} 的跳转规则。${detail}` })),
    ]
  }).sort((a, b) => a.from.localeCompare(b.from))
}
