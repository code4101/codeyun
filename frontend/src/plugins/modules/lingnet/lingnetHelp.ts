import type { LingnetTab } from './lingnetNavigation'

const docs = import.meta.glob<string>('@lingnet/docs/*.md', { query: '?raw', import: 'default' })
const helpPages = new Map(Object.entries(docs).map(([path, load]) => [path.slice(path.lastIndexOf('/') + 1, -3), load]))

export function lingnetHelp(tab: LingnetTab) {
  return helpPages.get(tab)
}
