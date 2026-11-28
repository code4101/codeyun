import type { JsonBodyProjection } from '../web/forward-python.mts'

export const freebillDashboardPath = '/api/freebill/dashboard'
export const freebillDashboardProgramPath = '/api/freebill/dashboard-program'

type CategoryNode = {
  name: string
  value: number
  count: number
  children?: CategoryNode[]
  is_remainder?: boolean
  remainder_items?: CategoryNode[]
}
type CategoryPath = Array<{ dimension: string; value: string }>
type DashboardInputs = {
  summary: Record<string, number>
  sources: unknown[]
  direction_category_tree: CategoryNode[]
  category_tree: CategoryNode[]
  category_dimensions: string[]
  trend_rows_desc: unknown[]
  trend_granularity: string
}

/** Put the SQL aggregates into the dashboard's tree, navigation paths and chart order. */
export const freebillDashboardProjection: JsonBodyProjection = {
  mediaType: 'application/vnd.codeyun.freebill-dashboard-snapshot+json',
  nativeHeader: 'X-CodeYun-Freebill-Dashboard',
  maxBytes: 8 * 1024 * 1024,
  loopbackOnly: true,
  transform(body) {
    const { summary, direction_category_tree, category_tree, category_dimensions, trend_rows_desc, ...charts } =
      body as DashboardInputs

    function annotate(rows: CategoryNode[], path: CategoryPath): unknown[] {
      return rows.map(row => {
        if (row.is_remainder) return { ...row, remainder_items: annotate(row.remainder_items!, path) }
        const dimension = category_dimensions[path.length]!
        const nextPath = [...path, { dimension, value: String(row.name || '') }]
        return { ...row, dimension, path: nextPath,
          ...(row.children ? { children: annotate(row.children, nextPath) } : {}) }
      })
    }

    const categories = (name: string) => direction_category_tree.find(row => row.name === name)?.children ?? []
    return {
      ...charts,
      summary,
      income_categories: categories('收入'),
      expense_categories: categories('支出'),
      category_tree: annotate(category_tree, []),
      category_dimensions,
      monthly_trend: [...trend_rows_desc].reverse(),
    }
  },
}
