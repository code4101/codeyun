import React from 'react'
import { getFanxiuResourceIconUrl } from '@/api/fanxiu/catalogCommon'
import { RouteLink } from '@/router/RouteLink'
import type { RouteNavigation } from '@/router/reactRoute'
import { FanxiuRenderedText } from '../FanxiuRenderedText'
import { buildFanxiuResourceHref, parseFanxiuEffectRows, type FanxiuResourceLinkTarget } from '../resourceRenderer'
import { readResourceDescription, readResourceEffect, type ResourceCard, type ResourceType } from './resourceDetail'

type Props = {
  card: ResourceCard
  type: ResourceType
  id: string
  label: string
  links: Map<string, FanxiuResourceLinkTarget[]>
  navigation: RouteNavigation
}

export function ResourceDetailPanel({ card, type, id, label, links, navigation }: Props) {
  const name = String(card.name || id || '凡修资源')
  const iconUrl = getFanxiuResourceIconUrl('icon' in card ? card.icon : undefined)
  const qualityColor = type === 'item' && 'quality_color' in card ? String(card.quality_color || '').trim().replace(/^#/, '') : ''
  const qualityStyle = /^[0-9a-f]{6}$/i.test(qualityColor) ? { color: `#${qualityColor}` } : undefined
  const description = readResourceDescription(card)
  const effect = readResourceEffect(card, description)
  const itemEffects = 'show_effect' in card ? parseFanxiuEffectRows(card.show_effect) : []
  const rewards = 'optional_gift_rewards' in card ? card.optional_gift_rewards ?? [] : []
  const meta = resourceMetaRows(card, type)

  return <section className="resource-panel">
    <header className="detail-head">
      <span className="object-icon">
        <span className="icon-fallback" aria-hidden="true">{name.slice(0, 1)}</span>
        {iconUrl && <img src={iconUrl} alt={name} loading="lazy" />}
      </span>
      <div className="detail-title">
        <h3 style={qualityStyle}>{name}</h3>
        <div className="detail-meta"><span>ID {id}</span><span>{label}</span></div>
      </div>
    </header>

    {description && <section className="object-section intro-section">
      <h4>简介</h4>
      <FanxiuRenderedText value={description} linkTargetGroups={links} tone="light" />
    </section>}

    {meta.length > 0 && <section className="object-section meta-section">
      <h4>字段</h4>
      <ul className="effect-list">{meta.map(row => <li key={row.label}>
        <span>{row.label}</span><strong style={row.label === '品质' ? qualityStyle : undefined}>{row.value}</strong>
      </li>)}</ul>
    </section>}

    {(effect || itemEffects.length > 0 || rewards.length > 0) && <section className="object-section">
      <h4>效果</h4>
      {effect && <FanxiuRenderedText className="game-rich-text" value={effect} linkTargetGroups={links} />}
      {itemEffects.length > 0 && <ul className="effect-list">{itemEffects.map(row => <li key={row.key}>
        <span>{row.name}</span><strong>{row.value}</strong>
      </li>)}</ul>}
      {rewards.length > 0 && <div className="linked-item-strip detail-items optional-gift-items">
        {rewards.map(item => {
          const itemId = String(item.id ?? '').trim()
          const itemName = String(item.name || item.id || '').trim()
          const count = String(item.count ?? '').trim()
          const icon = getFanxiuResourceIconUrl(item.icon)
          const key = `${itemId}-${count}`
          const content = <>
            <span className="linked-item-icon">{icon && <img src={icon} alt={itemName} loading="lazy" />}</span>
            <span>{count ? `${itemName} x${count}` : itemName}</span>
          </>
          return itemId
            ? <RouteLink key={key} className="linked-item clickable" navigation={navigation} to={buildFanxiuResourceHref('item', itemId)}>{content}</RouteLink>
            : <span key={key} className="linked-item">{content}</span>
        })}
      </div>}
    </section>}

    <details className="resource-source">
      <summary>原始资源</summary>
      <pre>{JSON.stringify(card, null, 2)}</pre>
    </details>
  </section>
}

function resourceMetaRows(card: ResourceCard, type: ResourceType) {
  const fields = card as ResourceCard & Record<string, unknown>
  const iconSource = [fields.icon_source_table, fields.icon_source_field]
    .map(value => String(value ?? '').trim()).filter(Boolean).join('.')
  const iconCount = Number(fields.icon_reuse_count ?? 0)
  const smallIconCount = Number(fields.small_icon_reuse_count ?? 0)
  const stone = type === 'item' ? Number(fields.stone_value) : 0
  return [
    ['品质', fields.quality_label || fields.quality_name || fields.quality],
    ['定位', fields.positioning],
    ['技能', fields.skill_name],
    ['时间', fields.time_kind_name],
    ['来源', fields.source_table],
    ['图标来源', iconSource],
    ['图标复用', iconCount > 1 ? String(fields.icon_quality_note ?? '').trim() || `主图标共用 ${iconCount} 项` : ''],
    ['小图标复用', smallIconCount > 1 ? String(fields.small_icon_quality_note ?? '').trim() || `小图标共用 ${smallIconCount} 项` : ''],
    ['价值灵石', Number.isFinite(stone) && stone > 0 ? stone : ''],
    ['状态', fields.presence_status],
  ].map(([label, value]) => ({ label: String(label), value: String(value ?? '').trim() }))
    .filter(({ value }) => value && value !== 'null' && value !== 'undefined')
}
