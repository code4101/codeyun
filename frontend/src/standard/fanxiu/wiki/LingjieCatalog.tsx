import React, { useEffect, useState, type MouseEvent } from 'react'
import { getFanxiuLingjieFeatureCard, searchFanxiuLingjieFeatureCards, type FanxiuLingjieCompactRow,
  type FanxiuLingjieFeatureCard, type FanxiuLingjieFeatureSearchItem, type FanxiuLingjieMainFeature,
  type FanxiuLingjieRuntimeSummary } from '@/api/fanxiu/lingjie'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuLinkedItemChip } from '../FanxiuLinkedItemChip'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { buildFanxiuResourceHref, type FanxiuResourceLinkTarget } from '../resourceRenderer'
import * as format from './lingjiePresentation'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { CharacterIcon, CharacterSection } from './WikiCharacterParts'
import { useWikiDetailText } from './useWikiDetailText'
import { compactText, splitFanxiuList, uniqueLabels } from './wikiPresentation'
import { getProgressionRenderedText, getProgressionSectionLines, getProgressionSectionTitle, getProgressionSections,
  isBlankProgressionLine, shouldRenderProgressionSections } from './wikiProgression'
import './wikiCharacterCatalog.css'
import './lingjieCatalog.css'

type RichText = ReturnType<typeof useWikiDetailText>
const source: PagedWikiSource<FanxiuLingjieFeatureSearchItem, FanxiuLingjieFeatureCard> = {
  tab: 'lingjie', label: '灵界词条', placeholder: '搜索灵界功法 / 道具 / 主词条 / 侧词条 / Feature',
  keyOf: row => String(row.gongfa_id),
  search: async ({ query, limit, offset }) => {
    const result = await searchFanxiuLingjieFeatureCards({ query, limit, offset })
    return { items: result.items, total: result.total, catalogPath: result.catalog_path }
  },
  loadDetail: getFanxiuLingjieFeatureCard,
}

function FeatureStructure({ feature, index, richText }: {
  feature: FanxiuLingjieMainFeature; index: number; richText: RichText
}) {
  return <article className="lingjie-feature-item">
    <div className="skill-item-head">
      <strong>{format.getLingjieMainFeatureTitle(feature, index)}</strong>
      <span>{!!feature.groups?.length && `Groups ${feature.groups.join(' / ')}`}</span>
    </div>
    {!!(feature.describe || feature.condition) && <div className="plain-rich-text compact">
      {feature.describe && <span>{feature.describe}</span>}{!!feature.condition && <span>{feature.condition}</span>}
    </div>}
    {!!feature.expanded_groups?.length && <div className="lingjie-group-list">{feature.expanded_groups.map(link =>
      <div className="lingjie-group" key={link.feature_group}>
        <div className="lingjie-group-head">
          <strong>{link.sample_names || `FeatureGroup ${link.feature_group}`}</strong>
          <span>{format.getLingjieGroupMeta(link)}</span>
        </div>
        {link.sample_features && <div className="feature-effects">{splitFanxiuList(link.sample_features, 8)
          .map((feature, index) => <span key={index}>{feature}</span>)}</div>}
        {link.sample_describes && <div className="feature-static-text" dangerouslySetInnerHTML={{ __html: richText(link.sample_describes, 'dark') }} />}
      </div>)}</div>}
  </article>
}

function LingjieProgression({ title, rows, primary = false, richText }: {
  title: string; rows?: FanxiuLingjieCompactRow[]; primary?: boolean; richText: RichText
}) {
  const render = (text: string) => richText(text, 'dark')
  const groups = format.buildLingjieProgressionViewGroups(rows, render)
  if (!groups.length) return null
  return <CharacterSection title={title} count={format.getLingjieProgressionSectionCount(groups, rows)}>
    <div className="progression-list">{groups.map(group => {
      const sections = primary && shouldRenderProgressionSections(group) ? getProgressionSections(group.first) : []
      const text = primary ? getProgressionRenderedText(group) : group.displayText
      const params = primary ? '' : format.getLingjieProgressionParamText(group)
      return <article className={`progression-item${group.merged ? ' merged' : ''}`} key={group.key}>
        <div className="progression-title"><div className="progression-title-main">
          <strong title={format.getLingjieProgressionTitleHint(group)}>{format.getLingjieProgressionDisplayTitle(group)}</strong>
          {!!group.inheritedBadges.length && <span className="inherit-strip">{group.inheritedBadges.map(badge =>
            <span className="inherit-badge" key={badge.key} tabIndex={0}>{badge.label}
              <span className="inherit-tooltip-content" role="tooltip"
                dangerouslySetInnerHTML={{ __html: badge.html || render(badge.title) }} />
            </span>)}</span>}
        </div><span>{format.getLingjieProgressionMeta(group)}</span></div>
        {params && <div className="attr-strip"><span><b>param</b>{params}</span></div>}
        {sections.length ? <div className="progression-section-list">{sections.map((section, index) => {
          const title = getProgressionSectionTitle(section)
          const lines = getProgressionSectionLines(section)
          return <div className="progression-section-block" key={index}>
            {title && <div className="progression-section-title" dangerouslySetInnerHTML={{ __html: render(title) }} />}
            {!!lines.length && <div className="progression-section-body">{lines.map((line, index) =>
              <p key={index} className={isBlankProgressionLine(line) ? 'empty' : undefined}
                dangerouslySetInnerHTML={{ __html: render(line) }} />)}</div>}
          </div>
        })}</div> : text && <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: render(text) }} />}
      </article>
    })}</div>
  </CharacterSection>
}

function BattleProfile({ summary }: { summary: FanxiuLingjieRuntimeSummary }) {
  return <CharacterSection title="战斗画像" count={`${summary.timeline_count || 0} Timeline`}>
    <div className="runtime-stat-grid">{format.getRuntimeSummaryStats(summary).map(item => <span key={item}>{item}</span>)}</div>
    {!!summary.damage_families?.length && <div className="runtime-card-list">
      {summary.damage_families.map((family, index) => <article className="runtime-card" key={family.family_id || index}>
        <div className="skill-item-head"><strong>{format.getRuntimeFamilyTitle(family, index)}</strong>
          <span>{format.getRuntimeFamilyMeta(family)}</span></div>
        <div className="feature-effects">{format.getRuntimeFamilyBadges(family).map(item => <span key={item}>{item}</span>)}</div>
        {family.hit_times_ms && <div className="runtime-line"><b>命中时点</b><span>{format.formatRuntimeMsList(family.hit_times_ms)}</span></div>}
        {family.hurt_percents && <div className="runtime-line"><b>伤害段</b><span>{format.formatRuntimePercentList(family.hurt_percents, family.hit_count)}</span></div>}
        {family.sample_timelines && <div className="feature-effects">{format.getRuntimeTimelineBadges(family.sample_timelines)
          .map((item, index) => <span key={index}>{item}</span>)}</div>}
      </article>)}
    </div>}
    {!!summary.timeline_samples?.length && <div className="runtime-timeline-list">
      {summary.timeline_samples.map((timeline, index) => <article className="runtime-timeline" key={timeline.timeline_id || index}>
        <strong>{format.getRuntimeTimelineTitle(timeline, index)}</strong><span>{format.getRuntimeTimelineMeta(timeline)}</span>
      </article>)}
    </div>}
  </CharacterSection>
}

function LingjieDetails({ card, account, path }: {
  card: FanxiuLingjieFeatureCard; account: ReactRouteServices['account']; path?: string
}) {
  const [scope, setScope] = useState<HTMLDivElement | null>(null)
  const terms = uniqueLabels([card.main_feature_names, card.side_feature_names, ...(card.items ?? []).map(item => item.name)]).slice(0, 12)
  const localTargets: FanxiuResourceLinkTarget[] = [
    { alias: card.name, title: card.name, tab: 'lingjie', id: card.gongfa_id, preview: card.description, priority: 120 },
    ...(card.items ?? []).flatMap(item => item.id && item.name
      ? [{ alias: item.name, title: item.name, tab: 'item' as const, id: item.id, priority: 120 }] : []),
  ]
  const richText = useWikiDetailText(account, [
    card.name,
    card.description,
    ...(card.main_features ?? []).flatMap(feature => (feature.expanded_groups ?? []).map(group => group.sample_describes)),
    ...[...(card.main_pin_rows ?? []), ...(card.jie_rows ?? []), ...(card.star_rows ?? [])].map(row => row.describe),
  ], localTargets)
  return <div className="wiki-rich-details lingjie-details" ref={setScope}>
    <section className="detail-head">
      <CharacterIcon className="object-icon" name={card.name} icon={card.icon} />
      <div className="detail-title"><h3>{card.name}</h3>
        <div className="detail-meta"><span>ID {card.gongfa_id}</span><span>{format.getLingjieMeta(card)}</span></div>
      </div>
    </section>
    {!!card.items?.length && <div className="linked-item-strip detail-items">
      {card.items.map(item => <FanxiuLinkedItemChip item={item} key={String(item.id ?? item.row_key ?? item.name)} />)}
    </div>}
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    {card.description && <section className="object-section intro-section"><h4>简介</h4>
      <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(card.description) }} />
    </section>}
    {!!card.main_features?.length && <section className="object-section"><h4>词条结构</h4>
      <div className="lingjie-feature-list">{card.main_features.map((feature, index) =>
        <FeatureStructure key={String(feature.row_key ?? feature.id ?? index)} feature={feature} index={index} richText={richText} />)}</div>
    </section>}
    <LingjieProgression title="主词条品阶" rows={card.main_pin_rows} primary richText={richText} />
    <LingjieProgression title="进阶链" rows={card.jie_rows} richText={richText} />
    <LingjieProgression title="升星" rows={card.star_rows} richText={richText} />
    {card.runtime_summary && <BattleProfile summary={card.runtime_summary} />}
    <details className="source-details"><summary>来源</summary>
      <dl><dt>功法 ID</dt><dd>{card.gongfa_id}</dd><dt>目录</dt><dd>{path}</dd></dl>
    </details>
    <FanxiuResourceHover scope={scope} />
  </div>
}

export default function LingjieCatalog(services: ReactRouteServices) {
  const [menu, setMenu] = useState<{ href: string; x: number; y: number } | null>(null)
  useEffect(() => {
    if (!menu) return
    const close = () => setMenu(null)
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') close() }
    window.addEventListener('click', close)
    window.addEventListener('resize', close)
    window.addEventListener('scroll', close, true)
    window.addEventListener('keydown', escape)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('resize', close)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('keydown', escape)
    }
  }, [menu])
  function openMenu(event: MouseEvent<HTMLButtonElement>, row: FanxiuLingjieFeatureSearchItem) {
    event.preventDefault()
    setMenu({ href: buildFanxiuResourceHref('lingjie', row.gongfa_id), x: Math.max(8, Math.min(event.clientX, innerWidth - 162)),
      y: Math.max(8, Math.min(event.clientY, innerHeight - 46)) })
  }
  return <>
    <PagedWikiCatalog services={services} source={source} onRowContextMenu={openMenu} renderRow={row => <>
      <CharacterIcon className="object-row-icon" name={row.name} icon={row.icon} lazy />
      <span className="object-row-main"><span className="object-row-title">{row.name}</span>
        <span className="object-row-meta">{format.getLingjieMeta(row)}</span>
        <span className="object-row-preview">{compactText(row.main_feature_names || row.side_feature_names || row.description_preview, 96)}</span>
      </span>
    </>} renderDetail={(item, _row, path) => <LingjieDetails card={item} account={services.account} path={path} />} />
    {menu && <a className="wiki-category-menu" style={{ left: menu.x, top: menu.y }} href={menu.href}
      target="_blank" rel="noopener noreferrer">独立窗口打开</a>}
  </>
}
