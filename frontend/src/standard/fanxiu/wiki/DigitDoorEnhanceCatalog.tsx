import React, { useState } from 'react'
import { getFanxiuDigitDoorEnhanceGroup, searchFanxiuDigitDoorEnhanceGroups,
  type FanxiuDigitDoorEnhance as Enhance, type FanxiuDigitDoorEnhanceGroup as Group,
  type FanxiuDigitDoorEnhanceGroupSearchItem as GroupRow, type FanxiuDigitDoorEnhanceRef as EnhanceRef } from '@/api/fanxiu/digitDoor'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { normalizeWikiSearch } from './NativeCatalogSearch'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { useWikiDetailText } from './useWikiDetailText'
import './wikiCharacterCatalog.css'

const source: PagedWikiSource<GroupRow, Group> = {
  tab: 'digitdoor_enhance',
  label: '数字门强化',
  placeholder: '搜索数字门强化 / 条件 / 前置 / 互斥 / ID',
  keyOf: row => String(row.id ?? row.char_id ?? ''),
  search: searchFanxiuDigitDoorEnhanceGroups,
  loadDetail: async id => (await getFanxiuDigitDoorEnhanceGroup(id)).group,
}

function groupMeta(row: GroupRow) {
  return [row.char_id && `Group ${row.char_id}`, row.enhance_count && `${row.enhance_count} 强化`,
    row.condition_count && `${row.condition_count} 条条件`, row.mutex_count && `${row.mutex_count} 互斥`].filter(Boolean).join(' · ')
}

function refLabel(ref: EnhanceRef) {
  const name = ref.name?.trim()
  return name ? `${name}(${ref.id ?? ''})` : String(ref.id ?? '')
}

function EnhanceNode({ item, richText }: { item: Enhance; richText: (value?: string) => string }) {
  const meta = [item.quality_label && `${item.quality_label}品`, item.type_label,
    item.limit && `上限 ${item.limit}`, item.weight && `权重 ${item.weight}`].filter(Boolean).join(' · ')
  const prereqs = (item.prereqs ?? []).map(refLabel)
  const mutexes = (item.mutexes ?? []).map(refLabel)
  const ranges = (item.level_ranges ?? []).map(row => `Lv${row.min_level ?? '?'}-${row.max_level ?? '?'}`)
  const levels = ranges.length ? `等级 ${ranges.join(' / ')}` : ''
  const condition = [prereqs.length && `前置 ${prereqs.join(' / ')}`, levels,
    mutexes.length && `互斥 ${mutexes.join(' / ')}`].filter(Boolean).join(' · ') || '无条件'
  const badges = [...prereqs.map(label => `前置 ${label}`), ...mutexes.map(label => `互斥 ${label}`), levels,
    ...(item.unlock_show ?? []).map(ref => `后续 ${refLabel(ref)}`)].filter(Boolean)
  return <article className="doupo-strength-item">
    <div className="skill-item-head"><strong>{item.name || item.id}</strong><span>{meta}</span></div>
    <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: richText(item.description) }} />
    <div className="doupo-logic-chip-row compact"><span>{condition}</span></div>
    {!!badges.length && <div className="doupo-logic-chip-row compact">
      {badges.map((badge, index) => <span key={`${badge}-${index}`}>{badge}</span>)}
    </div>}
  </article>
}

function EnhanceDetails({ group, account }: { group: Group; account: ReactRouteServices['account'] }) {
  const [scope, setScope] = useState<HTMLElement | null>(null)
  const items = group.enhances ?? []
  const terms = [...new Set([group.name, ...items.map(item => item.name),
    ...items.flatMap(item => (item.prereqs ?? []).map(ref => ref.name))].map(term => term?.trim()).filter(Boolean))].slice(0, 12)

  const richText = useWikiDetailText(account, [group.name, group.description, ...items.map(item => item.description)])
  return <div ref={setScope} className="wiki-rich-details wiki-character-details">
    <header className="detail-head">
      <div className="reward-config-detail-badge">{group.char_id || '强'}</div>
      <div className="detail-title"><h3>{group.name}</h3>
        <div className="detail-meta">
          {Boolean(group.char_id) && <span>Group {group.char_id}</span>}
          <span>{group.enhance_count || items.length} 个强化</span>
          <span>{items.filter(item => item.condition_raw).length} 条条件</span>
        </div>
      </div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    {group.description && <section className="object-section intro-section">
      <h4>基础效果</h4>
      <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(group.description) }} />
    </section>}
    {!!items.length && <section className="object-section">
      <div className="section-row"><h4>强化条件树</h4><span className="section-count">{items.length} 节点</span></div>
      <div className="doupo-strength-list">
        {items.map((item, index) => <EnhanceNode key={item.id ?? index} item={item} richText={richText} />)}
      </div>
    </section>}
    <section className="object-section item-field-section"><h4>配置边界</h4><dl>
      <dt>组 ID</dt><dd>{group.char_id || '-'}</dd>
      <dt>条件说明</dt><dd>PR 为前置强化，MU 为互斥，TCLV 为等级区间；该 group key 不直接等同数字门角色 id。</dd>
    </dl></section>
    <FanxiuResourceHover scope={scope} />
  </div>
}

export default function DigitDoorEnhanceCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={row => {
    const text = normalizeWikiSearch(row.enhance_preview || row.description_preview || '')
    const preview = text.length <= 108 ? text : `${text.slice(0, 108).trimEnd()}...`
    return <><span className="reward-config-badge">{row.char_id || '强'}</span>
      <span className="object-row-main"><span className="object-row-title">{row.name}</span>
        <span className="object-row-meta">{groupMeta(row)}</span><span className="object-row-preview">{preview}</span>
      </span>
    </>
  }} renderDetail={group => <EnhanceDetails group={group} account={services.account} />} />
}
