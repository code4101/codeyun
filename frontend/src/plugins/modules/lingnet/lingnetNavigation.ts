export const lingnetGroups = [
  [
    { key: 'sessions', label: '会话', hint: '本机会话与设备间消息' },
    { key: 'collection', label: '评论收藏', hint: '检索收藏的消息与评论' },
  ],
  [
    { key: 'skills', label: '技能', hint: '查看和配置本机 AI 的技能' },
    { key: 'memory', label: '记忆', hint: '本机 AI 的记忆与常驻指令' },
  ],
  [
    { key: 'combos', label: 'AI 搭配', hint: '管理执行器、API 资源和模型的搭配' },
    { key: 'node', label: '设备设置', hint: '管理本机和其他设备' },
  ],
] as const

export type LingnetTab = (typeof lingnetGroups)[number][number]['key']
const knownTabs = new Set<string>(lingnetGroups.flat().map(({ key }) => key))
const storageKey = 'lingnet:tab'

export function lingnetTabFromHash(hash: string): LingnetTab | undefined {
  const head = hash.replace(/^#/, '').split('/')[0]
  if (head === 'feedback') return 'collection'
  if (['chat', 'terminal', 'collab', 'messages'].includes(head)) return 'sessions'
  return knownTabs.has(head) ? head as LingnetTab : undefined
}

export function savedLingnetTab(): LingnetTab {
  try {
    const saved = localStorage.getItem(storageKey)
    if (saved !== null && knownTabs.has(saved)) return saved as LingnetTab
  } catch { /* Storage is optional. */ }
  return 'sessions'
}

export function rememberLingnetTab(tab: LingnetTab) {
  try { localStorage.setItem(storageKey, tab) } catch { /* Storage is optional. */ }
}
