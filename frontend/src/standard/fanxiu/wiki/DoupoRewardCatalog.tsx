import React from 'react'
import { getFanxiuDoupoTDRewardConfig, searchFanxiuDoupoTDRewardConfigs,
  type FanxiuDoupoTDRewardConfigRewardItem as RewardItem, type FanxiuDoupoTDRewardConfigSearchItem as RewardConfig } from '@/api/fanxiu/doupo'
import type { ReactRouteServices } from '@/router/reactRoute'
import { normalizeWikiSearch } from './NativeCatalogSearch'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'

const settlement = [
  ['配置展示', 'Level.reward / rewardShow', '用于预览和图标渲染'],
  ['字段解析', 'ITEM -> Item_Item', 'code / amount / extraMark 已映射'],
  ['到账依据', 'rewardResults 回包', 'SM_DoupoTDGamePlayer'],
]

function rewardKey(item: RewardConfig) { return `${item.source_table}:${item.config_id}` }

function sourceLabel(source: string) {
  const text = source.trim()
  if (text === 'Level') return '关卡奖励'
  if (text === 'DoupoPreLevelReward') return '章节预览'
  return text || '奖励'
}

function sourceBadge(source: string) {
  const text = source.trim()
  if (text === 'Level') return '关'
  if (text === 'DoupoPreLevelReward') return '章'
  return Array.from(text || '奖')[0]
}

function rewardTitle(item: RewardConfig) {
  return item.name?.trim() || `${sourceLabel(item.source_table)} ${String(item.layer ?? '').trim() || item.config_id}`
}

function rewardMeta(item: RewardConfig) {
  return [sourceLabel(item.source_table), item.stage && `章节 ${item.stage}`, item.layer && `关卡 ${item.layer}`,
    item.sub_layer && `小关 ${item.sub_layer}`, item.reward_count && `${item.reward_count}项`].filter(Boolean).join(' · ')
}

function rewardPreview(item: RewardConfig) {
  const text = normalizeWikiSearch(item.reward_items || item.reward_title || item.raw_rewards || '')
  return text.length <= 118 ? text : `${text.slice(0, 118).trimEnd()}...`
}

function resultNote(item: RewardItem) {
  const note = item.reward_result?.note?.trim() ?? ''
  if (note.includes('omits extraMark')) return '未写 extraMark，客户端按 0 处理'
  if (note.includes('negative amount')) return '静态预览使用负数占位，最终数量看回包'
  return note
}

function resultBadges(item: RewardItem) {
  const result = item.reward_result
  if (!result) return []
  const type = result.runtime_reward_type_name?.trim()
  const number = String(result.runtime_reward_type ?? '').trim()
  const code = String(result.code ?? item.item_id ?? '').trim()
  const amount = String(result.amount ?? item.count ?? '').trim()
  const mark = String(result.extra_mark ?? item.extra_mark ?? '0').trim()
  return [type && `${type}${number ? `(${number})` : ''}`, code && `code ${code}`, amount && `amount ${amount}`,
    mark && `extraMark ${mark}`].filter(Boolean)
}

function RewardRow({ item }: { item: RewardItem }) {
  const name = String(item.item_name || item.item_id || item.raw || '').trim()
  const mark = item.reward_result?.extra_mark_name
  const meta = [item.quality_name, item.item_id && `ID ${item.item_id}`,
    mark !== 'RewardType.ExtraMark.Common' && mark].filter(Boolean).join(' · ')
  const badges = resultBadges(item)
  const note = resultNote(item)
  return <article className="reward-config-item">
    <strong>{item.text || (item.count ? `${name}x${item.count}` : name)}</strong>
    {!!badges.length && <div className="reward-result-badges">{badges.map(badge => <span key={badge}>{badge}</span>)}</div>}
    <small>{meta}</small>
    {note && <small className="reward-result-note">{note}</small>}
  </article>
}

function RewardDetails({ item }: { item: RewardConfig }) {
  const items = item.items ?? []
  const terms = [...new Set([item.reward_title, ...items.map(row => row.item_name || row.item_id || '')]
    .map(term => String(term ?? '').trim()).filter(Boolean))].slice(0, 12)
  const fields = [['来源', sourceLabel(item.source_table)], ['配置 ID', item.config_id], ['Different', item.different],
    ['Stage', item.stage], ['Layer', item.layer], ['SubLayer', item.sub_layer], ['ShowPos', item.show_pos_id],
    ['标题', item.reward_title], ['奖励串', item.raw_rewards]]
  return <>
    <header className="detail-head">
      <div className="reward-config-detail-badge">{sourceBadge(item.source_table)}</div>
      <div className="detail-title"><h3>{rewardTitle(item)}</h3>
        <div className="detail-meta">
          <span>{sourceLabel(item.source_table)}</span><span>ID {item.config_id}</span>
          {Boolean(item.reward_count) && <span>{item.reward_count} 项奖励</span>}
        </div>
      </div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    <section className="object-section reward-boundary-section">
      <div className="section-row"><h4>结算边界</h4><span className="section-count">静态配置 / 服务端结果</span></div>
      <div className="reward-boundary-grid">{settlement.map(([title, field, description]) => <div key={title}>
        <strong>{title}</strong><span>{field}</span><small>{description}</small>
      </div>)}</div>
    </section>
    {!!items.length && <section className="object-section">
      <div className="section-row"><h4>奖励列表</h4><span className="section-count">{items.length} 项</span></div>
      <div className="reward-config-item-grid">{items.map((row, index) => <RewardRow key={`${row.item_id}-${index}`} item={row} />)}</div>
    </section>}
    <section className="object-section item-field-section"><h4>配置字段</h4>
      <dl>{fields.map(([label, value]) => value != null && value !== '' && <React.Fragment key={label}>
        <dt>{label}</dt><dd>{value}</dd>
      </React.Fragment>)}</dl>
    </section>
  </>
}

const source: PagedWikiSource<RewardConfig, RewardConfig> = {
  tab: 'doupotd_reward',
  label: '斗破奖励',
  placeholder: '搜索斗破奖励 / 关卡 / 物品 / ID',
  keyOf: rewardKey,
  search: searchFanxiuDoupoTDRewardConfigs,
  detailFromRow: row => row,
  loadDetail: async key => {
    const index = key.indexOf(':')
    const table = index > 0 ? key.slice(0, index) : 'Level'
    const id = index > 0 ? key.slice(index + 1) : key
    return (await getFanxiuDoupoTDRewardConfig(table, id)).item
  },
}

export default function DoupoRewardCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source}
    renderRow={item => <>
      <span className="reward-config-badge">{sourceBadge(item.source_table)}</span>
      <span className="object-row-main"><span className="object-row-title">{rewardTitle(item)}</span>
        <span className="object-row-meta">{rewardMeta(item)}</span><span className="object-row-preview">{rewardPreview(item)}</span>
      </span>
    </>}
    renderDetail={item => <RewardDetails item={item} />} />
}
