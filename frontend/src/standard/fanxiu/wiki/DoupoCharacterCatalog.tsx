import React, { useState } from 'react'
import { getFanxiuDoupoTDPartnerCard, searchFanxiuDoupoTDPartnerCards, type FanxiuDoupoTDPartnerCard as Partner,
  type FanxiuDoupoTDPartnerSearchItem as PartnerRow, type FanxiuDoupoTDBuffRuntime as Buff,
  type FanxiuDoupoTDLogicSkill as LogicSkill, type FanxiuDoupoTDWeightedCardEntry as WeightedCard } from '@/api/fanxiu/doupo'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { CharacterIcon, CharacterSection } from './WikiCharacterParts'
import { useWikiDetailText } from './useWikiDetailText'
import { compactText } from './wikiPresentation'
import * as format from './doupoCharacterPresentation'
import './wikiCharacterCatalog.css'
import './doupoCharacterCatalog.css'

const source: PagedWikiSource<PartnerRow, Partner> = {
  tab: 'doupotd',
  label: '斗破角色',
  placeholder: '搜索斗破角色 / 技能 / 卡牌 / 强化',
  keyOf: row => String(row.id),
  search: searchFanxiuDoupoTDPartnerCards,
  loadDetail: async id => (await getFanxiuDoupoTDPartnerCard(id)).card,
}

function ChipRow({ chips, style = '' }: { chips: string[]; style?: string }) {
  return chips.length ? <div className={`doupo-logic-chip-row${style ? ` ${style}` : ''}`}>
    {chips.map((chip, index) => <span key={`${chip}-${index}`}>{chip}</span>)}
  </div> : null
}

function BuffPanel({ buff }: { buff: Buff }) {
  const lines = format.getDoupoTDBuffExtraLines(buff)
  const hint = format.getDoupoTDBuffFlowHint(buff)
  const functions = format.getDoupoTDBuffFlowFunctions(buff)
  return <div className="doupo-buff-row">
    <div className="doupo-buff-main"><strong>{format.getDoupoTDBuffTitle(buff)}</strong><small>{format.getDoupoTDBuffMeta(buff)}</small></div>
    <ChipRow chips={format.getDoupoTDBuffFlagLabels(buff)} style="compact" />
    {!!lines.length && <div className="doupo-buff-extra">{lines.map((line, index) => <span key={`${line}-${index}`}>{line}</span>)}</div>}
    {(hint || functions.length > 0) && <div className="doupo-buff-flow">
      {hint && <p>{hint}</p>}
      <ChipRow chips={format.getDoupoTDBuffFlowChips(buff)} style="compact flow" />
      {!!functions.length && <div className="doupo-buff-flow-functions">{functions.map((item, index) =>
        <span key={`${item.name}-${index}`}>{format.getDoupoTDBuffFlowFunctionLabel(item)}</span>)}</div>}
    </div>}
  </div>
}

function SkillLogic({ skills }: { skills?: LogicSkill[] }) {
  if (!skills?.length) return null
  return <CharacterSection title="技能逻辑" count={`${skills.length} 行`}>
    <div className="doupo-logic-list">{skills.map((skill, index) => <article className="doupo-logic-item" key={skill.id ?? index}>
      <div className="skill-item-head"><strong>{format.getDoupoTDLogicSkillTitle(skill, index)}</strong>
        <span>{format.getDoupoTDLogicSkillMeta(skill)}</span></div>
      <ChipRow chips={format.getDoupoTDRuntimeTimelineChips(skill)} />
      {!!skill.runtime?.buffs?.length && <div className="doupo-buff-list">{skill.runtime.buffs.map((buff, buffIndex) =>
        <BuffPanel buff={buff} key={`${buff.source_kind}-${buff.id}-${buffIndex}`} />)}</div>}
    </article>)}</div>
  </CharacterSection>
}

function CardEntries({ entries }: { entries?: WeightedCard[] }) {
  return <div className="doupo-source-lines">{entries?.map((entry, index) =>
    <span key={`${entry.card_id}-${index}`}>{format.getDoupoTDEntryText(entry)}</span>)}</div>
}

function CardSources({ partner }: { partner: Partner }) {
  const draws = partner.draw_sources ?? []
  const pools = partner.compose_quality_sources ?? []
  const rewards = partner.compose_progress_rewards ?? []
  if (!(draws.length || pools.length || rewards.length)) return null
  return <CharacterSection title="来源与概率" count={`${draws.length + pools.length} 池`}>
    <div className="doupo-source-grid">
      {draws.map((item, index) => {
        const title = format.getDoupoTDDrawSourceTitle(item)
        return <article className="doupo-source-card" key={`draw-${item.id ?? index}`}>
          <div className="doupo-source-head">
            <CharacterIcon name={item.item ? item.item.name : partner.name} icon={item.item?.icon} alt={title}
              className="doupo-source-icon" lazy />
            <span><strong>{title}</strong><small>{format.getDoupoTDDrawSourceMeta(item)}</small></span>
          </div>
          <CardEntries entries={item.entries} />
        </article>
      })}
      {pools.map((item, index) => <article className="doupo-source-card compact-source" key={`compose-${item.id ?? index}`}>
        <div className="doupo-source-head"><span className="doupo-source-badge">合</span>
          <span><strong>{format.getDoupoTDComposeSourceTitle(item)}</strong><small>{format.getDoupoTDComposeSourceMeta(item)}</small></span>
        </div>
        <CardEntries entries={item.entries} />
      </article>)}
    </div>
    {!!rewards.length && <div className="doupo-progress-strip">{rewards.map((item, index) => <span key={item.id ?? index}>
      <strong>{format.getDoupoTDProgressRewardTitle(item)}</strong>{' '}{format.getDoupoTDRewardsText(item.rewards)}
    </span>)}</div>}
  </CharacterSection>
}

function CardTiers({ partner }: { partner: Partner }) {
  const cards = partner.compose_cards ?? []
  if (!cards.length) return null
  return <CharacterSection title="卡牌档位" count={`${cards.length} 张`}>
    <div className="doupo-compose-grid">{cards.map(card => {
      const attrs = format.getDoupoTDAttrText(card.attrs)
      return <article className="doupo-compose-card" key={card.id}>
        <div className="doupo-compose-head">
          <CharacterIcon name={partner.name} icon={card.show_item?.icon} alt={card.title} className="doupo-compose-icon" lazy />
          <span><strong>{card.title}</strong><small>{format.getDoupoTDComposeMeta(card)}</small></span>
        </div>
        {attrs && <div className="doupo-attr-text">{attrs.split('\n').map((line, index) => <span key={`${line}-${index}`}>{line}</span>)}</div>}
      </article>
    })}</div>
  </CharacterSection>
}

function PartnerDetails({ partner, row, account }: { partner: Partner; row?: PartnerRow; account: ReactRouteServices['account'] }) {
  const [scope, setScope] = useState<HTMLElement | null>(null)
  const terms = partner.terms?.slice(0, 12) ?? row?.terms?.slice(0, 8) ?? []
  const skills = partner.skills ?? []
  const strengths = partner.strengths ?? []
  const levels = partner.level_summary
  const richText = useWikiDetailText(account, [partner.name, partner.skill_description_rich,
    ...skills.map(skill => skill.skill_description_rich || skill.skill_description),
    ...strengths.map(item => item.skill_description_rich || item.skill_description)])

  return <div ref={setScope} className="wiki-rich-details wiki-character-details doupo-character-details">
    <header className="detail-head"><CharacterIcon name={partner.name} icon={partner.icon} className="object-icon" />
      <div className="detail-title"><h3>{partner.name}</h3><div className="detail-meta">
        <span>ID {partner.id}</span>{partner.positioning && <span>{partner.positioning}</span>}
        {partner.skill_name && <span>绝技 {partner.skill_name}</span>}
      </div></div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map((term, index) => <span key={`${term}-${index}`}>{term}</span>)}</div>}
    {partner.skill_description_rich && <section className="object-section intro-section"><h4>{partner.skill_name || '技能概览'}</h4>
      <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(partner.skill_description_rich) }} />
    </section>}
    {!!skills.length && <CharacterSection title="局内技能" count={`${skills.length} 条`}>
      <div className="doupo-skill-list">{skills.map((skill, index) => <article className="doupo-skill-item" key={skill.id ?? index}>
        <div className="skill-item-head"><strong>{skill.skill_name || skill.skill_title || skill.id}</strong>
          <span>{format.getDoupoTDSkillMeta(skill)}</span></div>
        <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: richText(skill.skill_description_rich || skill.skill_description) }} />
      </article>)}</div>
    </CharacterSection>}
    <SkillLogic skills={partner.logic_skills} />
    <CardSources partner={partner} />
    <CardTiers partner={partner} />
    {!!strengths.length && <CharacterSection title="角色强化" count={`${strengths.length} 条`}>
      <div className="doupo-strength-list">{strengths.map((item, index) => <article className="doupo-strength-item" key={item.id ?? index}>
        <div className="skill-item-head"><strong>{item.skill_name || item.id}</strong><span>{format.getDoupoTDStrengthMeta(item)}</span></div>
        <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: richText(item.skill_description_rich || item.skill_description) }} />
      </article>)}</div>
    </CharacterSection>}
    {levels && <section className="object-section item-field-section"><h4>配置摘要</h4><dl>
      <dt>等级</dt><dd>{levels.min_level || '-'} - {levels.max_level || '-'}{levels.level_count ? ` · ${levels.level_count} 行` : ''}</dd>
      <dt>默认技能</dt><dd>{levels.default_skill?.join(' / ') || '-'}</dd><dt>模型</dt><dd>{partner.model || '-'}</dd>
      <dt>解锁</dt><dd>{partner.unlock_description || partner.unlock_description1 || partner.unlock_condition || '-'}</dd>
    </dl></section>}
    <FanxiuResourceHover scope={scope} />
  </div>
}

export default function DoupoCharacterCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={row => <>
    <CharacterIcon name={row.name} icon={row.icon} className="object-row-icon" lazy />
    <span className="object-row-main"><span className="object-row-title">{row.name}</span>
      <span className="object-row-meta">{format.getDoupoTDMeta(row)}</span>
      <span className="object-row-preview">{compactText(row.skill_description_preview, 96)}</span>
    </span>
  </>} renderDetail={(partner, row) => <PartnerDetails partner={partner} row={row} account={services.account} />} />
}
