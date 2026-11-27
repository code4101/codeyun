import React, { useEffect, useState } from 'react'
import type { FanxiuItemCard, FanxiuItemEffectDetail, FanxiuItemSearchItem } from '@/api/fanxiu/items'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuLinkedItemChip } from '../FanxiuLinkedItemChip'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { buildFanxiuRewardPreview, cleanFanxiuDisplayText, cleanFanxiuPreview, sameFanxiuPreview,
  type FanxiuResourceLinkTarget } from '../resourceRenderer'
import { getCompressedItemEffectDetail } from './itemEffectFormula'
import * as itemFormat from './itemWikiPresentation'
import { formatRawValue } from './wikiPresentation'
import { buildProgressionDisplayGroups, buildProgressionViewGroups, getFeatureLinkEffects, getFeatureLinkStatus,
  getFeatureLinkTitle, getProgressionDisplayTitle, getProgressionTitleHint, hasFeatureLink,
  PROGRESSION_LABELS, PROGRESSION_ORDER, progressionConsumeSignature } from './wikiProgression'
import { getFirstTimelineLabel, getTimelineHintLabel, getTimelineHintTitle, getTimelineValueHints } from './wikiTimeline'
import { useWikiDetailText } from './useWikiDetailText'
import { CharacterIcon } from './WikiCharacterParts'

type RichText = ReturnType<typeof useWikiDetailText>
type DarkText = (value: string) => string
type ProgressionSelection = { progressionTab: string; onProgressionTabChange: (value: string) => void }

function EffectDetail({ detail, render }: { detail: FanxiuItemEffectDetail; render: DarkText }) {
  const compressed = getCompressedItemEffectDetail(detail)
  return <div className="item-effect-detail"><div className="item-effect-detail-title">
    <strong>{detail.title || '详细效果'}</strong>{detail.subtitle && <span>{detail.subtitle}</span>}
  </div>
    {compressed ? <>
      {compressed.introParts.map((part, index) => <div key={index} className="game-rich-text item-effect-formula-intro"
        dangerouslySetInnerHTML={{ __html: render(part) }} />)}
      <div className="item-effect-formula-list">{compressed.groups.map(group => <article key={group.key} className="item-effect-formula-row">
        <div className="item-effect-formula-title"><strong>{group.rangeLabel}</strong><span>{group.countLabel}</span></div>
        <div className="game-rich-text" dangerouslySetInnerHTML={{ __html: render(group.text) }} />
      </article>)}</div>
    </> : <div className="game-rich-text" dangerouslySetInnerHTML={{ __html: render(detail.description || detail.plain_description || '') }} />}
  </div>
}

function ItemProgression({ card, render, progressionTab, onProgressionTabChange }: {
  card: FanxiuItemCard; render: DarkText
} & ProgressionSelection) {
  const progression = card.progression ?? {}
  const tabs = PROGRESSION_ORDER.filter(key => progression[key]?.length)
  const tab = tabs.includes(progressionTab) ? progressionTab : tabs[0] ?? ''
  useEffect(() => {
    if (progressionTab !== tab) onProgressionTabChange(tab)
  }, [onProgressionTabChange, progressionTab, tab])
  if (!tab) return null
  const rows = progression[tab]
  const groups = buildProgressionViewGroups(buildProgressionDisplayGroups(rows), render)

  return <section className="object-section">
    <div className="section-row"><h4>进阶链</h4><div role="tablist" aria-label="进阶类型" className="item-progression-tabs">
      {tabs.map(key => <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => onProgressionTabChange(key)}>
        {PROGRESSION_LABELS[key] ?? key} {progression[key].length}
      </button>)}</div>
    </div>
    <div className="progression-list">{groups.map(group => {
      const signature = progressionConsumeSignature(group.first.consume_items)
      const showItems = signature && signature !== progressionConsumeSignature(rows[group.startIndex - 1]?.consume_items)
      const effects = getFeatureLinkEffects(group.first)
      return <article className={`progression-item${group.merged ? ' merged' : ''}`} key={group.key}>
        <div className="progression-title"><div className="progression-title-main">
          <strong title={getProgressionTitleHint(group)}>{getProgressionDisplayTitle(group)}</strong>
          {!!group.inheritedBadges.length && <span className="inherit-strip">{group.inheritedBadges.map(badge =>
            <span className="inherit-badge" key={badge.key} tabIndex={0}>{badge.label}
              <span className="inherit-tooltip-content" role="tooltip" dangerouslySetInnerHTML={{ __html: badge.html || render(badge.title) }} />
            </span>)}</span>}
        </div></div>
        {!!group.displayAttrEntries.length && <div className="attr-strip">{group.displayAttrEntries.map(entry =>
          <span key={entry.key}><b>{entry.label}</b>{entry.value}</span>)}</div>}
        {showItems && <div className="linked-item-strip progression-items">{group.first.consume_items?.map((item, index) =>
          <FanxiuLinkedItemChip item={item} key={`${item.id}-${index}`} compact />)}</div>}
        {group.displayText && <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: render(group.displayText) }} />}
        {hasFeatureLink(group.first) && <div className="feature-link">
          <div className="feature-link-title"><span>{getFeatureLinkStatus(group.first)}</span><strong>{getFeatureLinkTitle(group.first)}</strong></div>
          {effects.length ? <div className="feature-effects">{effects.map((effect, index) => <span key={index}>{effect}</span>)}</div>
            : group.first.feature_link?.source_describe && <div className="feature-static-text"
              dangerouslySetInnerHTML={{ __html: render(group.first.feature_link.source_describe) }} />}
        </div>}
        {group.displayFazeSummary && <div className="faze-resource"><div className="faze-title"><span>{group.displayFazeSummary.title}</span></div>
          {!!group.displayFazeSummary.tips.length && <div className="faze-tips">{group.displayFazeSummary.tips.map((tip, index) =>
            <span key={index}>{tip.code && <b>{tip.code}</b>}{tip.text}</span>)}</div>}
        </div>}
      </article>
    })}</div>
  </section>
}

export function ItemWikiDetail({ card, row, account, catalogPath, progressionTab, onProgressionTabChange }: {
  card: FanxiuItemCard; row?: FanxiuItemSearchItem; account: ReactRouteServices['account']; catalogPath?: string
} & ProgressionSelection) {
  const [scope, setScope] = useState<HTMLDivElement | null>(null)
  const progressionRows = Object.values(card.progression ?? {}).flat()
  const rewards = card.optional_gift_rewards ?? []
  const effects = card.effect_details ?? []
  const description = cleanFanxiuDisplayText(card.description || card.effect_description)
  const effectPreview = cleanFanxiuDisplayText(card.effect_description)
  const localTargets: FanxiuResourceLinkTarget[] = [
    { alias: card.name, title: card.name, tab: 'item', id: card.id, preview: description, priority: 125,
      effect_text_preview: sameFanxiuPreview(effectPreview, card.description) ? '' : effectPreview,
      effect_preview: cleanFanxiuPreview(card.show_effect), reward_preview: buildFanxiuRewardPreview(rewards) },
    ...[...rewards, ...progressionRows.flatMap(item => item.consume_items ?? [])].flatMap(item => item.id && item.name
      ? [{ alias: item.name, title: item.name, tab: 'item' as const, id: item.id,
        preview: cleanFanxiuDisplayText(item.description), priority: 120 }] : []),
  ]
  const richText: RichText = useWikiDetailText(account, [
    card.name, card.description, card.effect_description, ...effects.map(effect => effect.description || effect.plain_description),
    ...progressionRows.flatMap(item => [item.describe, item.feature_link?.source_describe]),
  ], localTargets)
  const render = (text: string) => richText(text, 'dark')
  const terms = card.terms?.slice(0, 12) ?? row?.terms?.slice(0, 8) ?? []
  const category = itemFormat.getItemCategoryLabel(card)
  const firstTime = getFirstTimelineLabel(card)
  const hints = getTimelineValueHints(card)
  const fields = [
    ['类型', itemFormat.getItemTypeDisplay(card)], ['子类', itemFormat.getItemSubTypeDisplay(card)],
    ['图标来源', itemFormat.getItemIconSourceDisplay(card)], ['图标复用', itemFormat.getItemIconQualityDisplay(card)],
    ['小图标复用', itemFormat.getItemSmallIconQualityDisplay(card)], ['effectValue', formatRawValue(card.effect_value)],
    ['canUse', card.can_use || ''], ['backpack', card.backpack || ''],
  ].filter(([, value]) => value)
  return <div className="wiki-rich-details item-wiki-details" ref={setScope}>
    <section className="detail-head"><CharacterIcon name={card.name} icon={card.icon || card.small_icon} className="object-icon" />
      <div className="detail-title"><h3>{card.name}</h3><div className="detail-meta">
        <span>ID {card.id}</span><span className="quality-label" title={itemFormat.getItemQualityTitle(card)}
          dangerouslySetInnerHTML={{ __html: render(itemFormat.getItemQualityLabel(card)) }} />
        {category && <span>{category}</span>}{!!card.overlay && <span>堆叠 {card.overlay}</span>}{firstTime && <span>{firstTime}</span>}
      </div></div>
    </section>
    {!!terms.length && <div className="term-strip">{terms.map((term, index) => <span key={index}>{term}</span>)}</div>}
    {!!hints.length && <div className="time-hint-strip"><strong>时间线索</strong>{hints.map((hint, index) =>
      <span key={index} title={getTimelineHintTitle(hint)}>{getTimelineHintLabel(hint)}</span>)}</div>}
    {card.description && <section className="object-section intro-section"><h4>简介</h4>
      <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(card.description) }} />
    </section>}
    {!!(card.effect_description || effects.length || rewards.length) && <section className="object-section"><h4>效果</h4>
      {card.effect_description && <div className="game-rich-text" dangerouslySetInnerHTML={{ __html: render(card.effect_description) }} />}
      {effects.map((effect, index) => <EffectDetail detail={effect} render={render} key={index} />)}
      {!!rewards.length && <div className="linked-item-strip detail-items optional-gift-items">
        {rewards.map((item, index) => <FanxiuLinkedItemChip item={item} key={`${item.id}-${index}`} />)}
      </div>}
    </section>}
    <ItemProgression card={card} render={render} progressionTab={progressionTab} onProgressionTabChange={onProgressionTabChange} />
    {!!fields.length && <section className="object-section item-field-section"><h4>字段</h4>
      <dl className="object-field-list">{fields.map(([label, value]) => <React.Fragment key={String(label)}>
        <dt>{label}</dt><dd>{value}</dd>
      </React.Fragment>)}</dl>
    </section>}
    <details className="source-details"><summary>来源</summary><dl>
      <dt>道具 ID</dt><dd>{card.id}</dd><dt>配置行</dt><dd>{card.source_row_key || '-'}</dd>
      <dt>配置表</dt><dd>{card.source_table || '-'}</dd><dt>目录</dt><dd>{catalogPath}</dd>
    </dl></details>
    <FanxiuResourceHover scope={scope} />
  </div>
}
