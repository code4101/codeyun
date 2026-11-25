export const PAGE_CONFIG_STORAGE_KEY = 'fanxiu:wiki:object-page-config'

export const WIKI_TABS = [
  { key: 'storage_bag', label: '储物袋' },
  { key: 'mail', label: '邮件' },
  { key: 'player_profile', label: '面板' },
  { key: 'lingquan_quiz', label: '灵泉题库' },
  { key: 'item', label: '道具' },
  { key: 'visual', label: '图片' },
  { key: 'asset', label: '素材' },
  { key: 'audio', label: '音乐' },
  { key: 'activity', label: '活动' },
  { key: 'gongfa', label: '功法' },
  { key: 'xianyuan', label: '仙缘' },
  { key: 'guide_video', label: '攻略视频' },
  { key: 'lingjie', label: '灵界词条' },
  { key: 'digitdoor', label: '数字门角色' },
  { key: 'digitdoor_level', label: '数字门关卡' },
  { key: 'digitdoor_enhance', label: '数字门强化' },
  { key: 'doupotd', label: '斗破角色' },
  { key: 'doupotd_reward', label: '斗破奖励' },
  { key: 'protocol', label: '协议' },
] as const

export type WikiTab = typeof WIKI_TABS[number]['key']

export const AUXILIARY_TOP_TAB_KEY = 'reverse'
export const AUXILIARY_WIKI_TABS: Array<{ key: WikiTab; label: string }> = [
  { key: 'visual', label: '图片' },
  { key: 'asset', label: '素材' },
  { key: 'audio', label: '音乐' },
  { key: 'digitdoor', label: '数字门角色' },
  { key: 'digitdoor_level', label: '数字门关卡' },
  { key: 'digitdoor_enhance', label: '数字门强化' },
  { key: 'doupotd', label: '斗破角色' },
  { key: 'doupotd_reward', label: '斗破奖励' },
  { key: 'protocol', label: '协议' },
]
const AUXILIARY_WIKI_TAB_KEYS = new Set<WikiTab>(AUXILIARY_WIKI_TABS.map(tab => tab.key))
export const TOP_WIKI_TABS = [
  { key: 'storage_bag', label: '储物袋' },
  { key: 'mail', label: '邮件' },
  { key: 'player_profile', label: '面板' },
  { key: 'lingquan_quiz', label: '灵泉题库' },
  { key: 'item', label: '道具' },
  { key: 'activity', label: '活动' },
  { key: 'gongfa', label: '功法' },
  { key: 'xianyuan', label: '仙缘' },
  { key: 'guide_video', label: '攻略视频' },
  { key: 'lingjie', label: '灵界词条' },
  { key: AUXILIARY_TOP_TAB_KEY, label: '逆向资料' },
] as const

export function isAuxiliaryWikiTab(tab: WikiTab) {
  return AUXILIARY_WIKI_TAB_KEYS.has(tab)
}

export function normalizeWikiTab(value: unknown, selectedAuxiliary: WikiTab = 'visual'): WikiTab | null {
  const tab = Array.isArray(value) ? String(value[0] ?? '') : String(value ?? '')
  if (tab === AUXILIARY_TOP_TAB_KEY) return selectedAuxiliary
  return WIKI_TABS.some(item => item.key === tab) ? tab as WikiTab : null
}
