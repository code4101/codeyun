import type { UrlCompatibilityRule } from './urlCompatibility'

/** The independent HTML entry redirects before any app router starts. */
export function collectHtmlCompatibility(source: string, html: string): UrlCompatibilityRule[] {
  return [...html.matchAll(/location\.replace\(["']([^"']+)["']\s*\+\s*location\.search\s*\+\s*location\.hash\)/g)].map(match => ({
    from: source.replace(/\/index\.html$/, '/'), to: match[1]!, kind: 'HTML 入口跳转', source,
    detail: '保留查询参数和锚点，替换当前历史记录。目录地址及 index.html 地址均适用。',
  }))
}
