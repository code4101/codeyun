import React, { useState } from 'react'
import { getFanxiuDigitDoorCharacterCard, searchFanxiuDigitDoorCharacterCards,
  type FanxiuDigitDoorCharacterCard as Character, type FanxiuDigitDoorCharacterSearchItem as CharacterRow,
  type FanxiuDigitDoorBuffRuntime as Buff } from '@/api/fanxiu/digitDoor'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { useWikiDetailText } from './useWikiDetailText'
import { compactText } from './wikiPresentation'
import { CharacterIcon, CharacterSection } from './WikiCharacterParts'
import * as format from './digitDoorCharacterPresentation'
import './wikiCharacterCatalog.css'

const source: PagedWikiSource<CharacterRow, Character> = {
  tab: 'digitdoor',
  label: '数字门角色',
  placeholder: '搜索数字门角色 / 技能 / 门效果 / Buff',
  keyOf: row => String(row.id),
  search: searchFanxiuDigitDoorCharacterCards,
  loadDetail: async id => (await getFanxiuDigitDoorCharacterCard(id)).card,
}

function BuffPanel({ buff }: { buff: Buff }) {
  const lines = format.getDigitDoorBuffLines(buff)
  return <div className="doupo-buff-row"><div className="doupo-buff-main">
    <strong>{format.getDigitDoorBuffTitle(buff)}</strong><small>{format.getDigitDoorBuffMeta(buff)}</small>
  </div>
  {!!lines.length && <div className="doupo-buff-extra">{lines.map((line, index) => <span key={`${line}-${index}`}>{line}</span>)}</div>}
  </div>
}

function BuffList({ buffs }: { buffs?: Buff[] }) {
  return buffs?.length ? <div className="doupo-buff-list">{buffs.map((buff, index) => <BuffPanel key={`${buff.id}-${index}`} buff={buff} />)}</div> : null
}

function CharacterDetails({ card, row, account }: { card: Character; row?: CharacterRow; account: ReactRouteServices['account'] }) {
  const [scope, setScope] = useState<HTMLElement | null>(null)
  const terms = card.terms?.slice(0, 12) ?? row?.terms?.slice(0, 8) ?? []
  const skills = card.skills ?? []
  const doors = card.door_effects ?? []
  const logic = card.logic_skills ?? []
  const enhancements = card.skill_enhance_effects ?? []
  const milestones = card.level_milestones ?? []
  const richText = useWikiDetailText(account, [card.name, card.skill_description, ...skills.map(skill => skill.skill_description),
    ...doors.map(door => door.show_tips)])

  return <div ref={setScope} className="wiki-rich-details wiki-character-details">
    <header className="detail-head">
      <CharacterIcon name={card.name} icon={card.icon} className="object-icon" />
      <div className="detail-title"><h3>{card.name}</h3><div className="detail-meta">
        <span>ID {card.id}</span>{card.quality_label && <span>{card.quality_label}品</span>}
        {card.positioning && <span>{card.positioning}</span>}{card.skill_name && <span>神通 {card.skill_name}</span>}
      </div></div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map((term, index) => <span key={`${term}-${index}`}>{term}</span>)}</div>}
    {card.skill_description && <section className="object-section intro-section"><h4>{card.skill_name || '技能概览'}</h4>
      <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(card.skill_description) }} />
    </section>}
    {!!skills.length && <CharacterSection title="局内技能" count={`${skills.length} 条`}>
      <div className="doupo-skill-list">{skills.map((skill, index) => <article key={skill.id ?? index} className="doupo-skill-item">
        <div className="doupo-source-head">
          <CharacterIcon className="doupo-source-icon" name={card.name} icon={skill.skill_icon} alt={skill.skill_name || card.name} lazy />
          <span><strong>{skill.skill_name || skill.skill_title_plain || skill.id}</strong><small>{format.getDigitDoorSkillMeta(skill)}</small></span>
        </div>
        <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: richText(skill.skill_description) }} />
        {skill.show_condition && <div className="doupo-logic-chip-row compact">
          <span dangerouslySetInnerHTML={{ __html: richText(skill.show_condition) }} />
        </div>}
        <BuffList buffs={skill.runtime?.buffs} />
      </article>)}</div>
    </CharacterSection>}
    {!!doors.length && <CharacterSection title="门效果" count={`${doors.length} 条`}>
      <div className="doupo-source-grid">{doors.map((door, index) => <article key={door.id ?? index} className="doupo-source-card">
        <div className="skill-item-head"><strong>{door.effect_show_plain || door.effect_show || door.id}</strong>
          <span>{format.getDigitDoorDoorMeta(door)}</span></div>
        {door.show_tips && <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: richText(door.show_tips) }} />}
        {!!door.skills?.length && <div className="doupo-source-lines">{door.skills.map((skill, skillIndex) => {
          const label = skill.skill_name || skill.skill_title_plain || skill.id
          const meta = format.getDigitDoorDoorSkillMeta(skill)
          return <span key={skill.id ?? skillIndex}>{label}{meta && ` · ${meta}`}</span>
        })}</div>}
      </article>)}</div>
    </CharacterSection>}
    {!!logic.length && <CharacterSection title="技能逻辑" count={`${logic.length} 行`}>
      <div className="doupo-logic-list">{logic.map((skill, index) => <article key={skill.id ?? index} className="doupo-logic-item">
        <div className="skill-item-head"><strong>{format.getDigitDoorLogicSkillTitle(skill, index)}</strong>
          <span>{format.getDigitDoorLogicSkillMeta(skill)}</span></div>
        {!!skill.buff_ids?.length && <div className="doupo-logic-chip-row">
          {skill.buff_ids.map((id, buffIndex) => <span key={`${id}-${buffIndex}`}>Buff {id}</span>)}
        </div>}
        <BuffList buffs={skill.buffs} />
      </article>)}</div>
    </CharacterSection>}
    {!!enhancements.length && <CharacterSection title="强化效果" count={`${enhancements.length} 条`}>
      <div className="doupo-strength-list">{enhancements.map((item, index) => {
        const lines = format.getDigitDoorEnhanceLines(item)
        return <article key={item.id ?? index} className="doupo-strength-item">
          <div className="skill-item-head"><strong>强化 {item.id}</strong><span>{format.getDigitDoorEnhanceMeta(item)}</span></div>
          {!!lines.length && <div className="doupo-logic-chip-row compact">{lines.map(line => <span key={line}>{line}</span>)}</div>}
          {item.buff && <BuffPanel buff={item.buff} />}
        </article>
      })}</div>
    </CharacterSection>}
    {!!milestones.length && <CharacterSection title="等级节点" count={`${milestones.length} 个`}>
      <div className="doupo-progress-strip">{milestones.map((item, index) => <span key={item.level ?? index}>
        <strong>{format.getDigitDoorLevelMilestoneTitle(item)}</strong>{' '}{format.getDigitDoorLevelMilestoneMeta(item)}
      </span>)}</div>
    </CharacterSection>}
    <section className="object-section item-field-section"><h4>配置摘要</h4><dl>
      <dt>等级</dt><dd>{card.min_level || '-'} - {card.max_level || '-'} · {card.level_count || 0} 行</dd>
      <dt>技能</dt><dd>{card.skill_count || 0} 展示 / {card.logic_skill_count || 0} 逻辑 / {card.skill_enhance_effect_count || 0} 强化</dd>
      <dt>门效果</dt><dd>{card.door_effect_count || 0} 条</dd>
      <dt>模型</dt><dd>{card.model || '-'}</dd>
    </dl></section>
    <FanxiuResourceHover scope={scope} />
  </div>
}

export default function DigitDoorCharacterCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={row => <>
    <CharacterIcon name={row.name} icon={row.icon} className="object-row-icon" lazy />
    <span className="object-row-main"><span className="object-row-title">{row.name}</span>
      <span className="object-row-meta">{format.getDigitDoorMeta(row)}</span>
      <span className="object-row-preview">{compactText(row.skill_description_preview, 96)}</span>
    </span>
  </>} renderDetail={(card, row) => <CharacterDetails card={card} row={row} account={services.account} />} />
}
