import React, { useState, type ReactNode } from 'react'
import { getFanxiuDigitDoorLevelConfig, searchFanxiuDigitDoorLevelConfigs,
  type FanxiuDigitDoorLevelConfig as Level, type FanxiuDigitDoorLevelConfigResponse as Detail,
  type FanxiuDigitDoorLevelSearchItem as LevelRow, type FanxiuDigitDoorRewardItem as Reward } from '@/api/fanxiu/digitDoor'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuResourceHover } from '../FanxiuResourceHover'
import { PagedWikiCatalog, type PagedWikiSource } from './PagedWikiCatalog'
import { useWikiDetailText } from './useWikiDetailText'
import { compactText, uniqueLabels } from './wikiPresentation'
import * as format from './digitDoorLevelPresentation'
import './digitDoorLevelCatalog.css'

const source: PagedWikiSource<LevelRow, Detail> = {
  tab: 'digitdoor_level',
  label: '数字门关卡',
  placeholder: '搜索数字门关卡 / 奖励 / 推荐 / 怪物 / ID',
  stagePreferenceKey: 'digitDoorStageFilter',
  keyOf: row => String(row.id),
  search: searchFanxiuDigitDoorLevelConfigs,
  loadDetail: getFanxiuDigitDoorLevelConfig,
}

function Section({ title, hint, className, children }: { title: string; hint: string; className?: string; children: ReactNode }) {
  return <section className={className ? `object-section ${className}` : 'object-section'}>
    <div className="section-row"><h4>{title}</h4><span className="section-count">{hint}</span></div>
    {children}
  </section>
}

function RewardList({ title, rows, description }: { title: string; rows?: Reward[]; description?: boolean }) {
  if (!rows?.length) return null
  return <Section title={title} hint={`${rows.length} 项`}>
    <div className="reward-config-item-grid">{rows.map((item, index) => {
      const badges = format.getDigitDoorRewardResultBadges(item)
      const note = format.getDigitDoorRewardResultNote(item)
      return <article className="reward-config-item" key={`${item.id}-${index}`}>
        <strong>{format.getDigitDoorLevelRewardText(item)}</strong>
        <small>{format.getDigitDoorLevelRewardMeta(item)}</small>
        {!!badges.length && <div className="reward-result-badges">{badges.map(badge => <span key={badge}>{badge}</span>)}</div>}
        {note && <small className="reward-result-note">{note}</small>}
        {description && item.item?.description && <small>{compactText(item.item.description, 120)}</small>}
      </article>
    })}</div>
  </Section>
}

function Chips({ items }: { items: string[] }) {
  return items.length ? <div className="digitdoor-monster-chip-row">{items.map(item => <span key={item}>{item}</span>)}</div> : null
}

function WaveHeader({ columns }: { columns: string[] }) {
  return <div className="digitdoor-wave-row head">{columns.map(label => <span key={label}>{label}</span>)}</div>
}

function Doors({ level }: { level: Level }) {
  const pools = level.door_refresh?.effect_pools ?? []
  const points = level.door_refresh?.points ?? []
  return <>
    {(!!level.customized_types?.length || level.door_type_counts) && <Section title="刷门配置" hint="Level -> DoorRefreshPoint" className="reward-boundary-section">
      <div className="reward-boundary-grid">
        <div><strong>{level.door_count || 0}</strong><span>刷门点</span><small>由 DoorRefreshPoint.level 汇总</small></div>
        <div><strong>{level.customized_types?.join(' / ') || '-'}</strong><span>customizedType</span>
          <small>{level.door_refresh?.summary?.pool_semantic_preview || '对应 SkillRefreshEffect 门效果池'}</small></div>
        <div><strong>{level.monster?.length || 0}</strong><span>怪物配置</span><small>{level.monster?.join(' / ') || '-'}</small></div>
      </div>
    </Section>}
    {!!pools.length && <Section title="门效果池" hint={`${pools.length} 池`} className="digitdoor-door-pool-section">
      <div className="digitdoor-door-pool-grid">{pools.map(pool => {
        const meta = format.getDigitDoorDoorEffectPoolMeta(pool)
        const chips = format.getDigitDoorDoorEffectPoolChips(pool)
        return <article className="digitdoor-door-pool-card" key={pool.customized_type || pool.semantic_label}>
          <header><strong>{format.getDigitDoorDoorEffectPoolTitle(pool)}</strong><small>{pool.effect_option_preview || '-'}</small></header>
          {!!meta.length && <div className="digitdoor-door-pool-meta">{meta.map(value => <span key={value}>{value}</span>)}</div>}
          {!!chips.length && <div className="digitdoor-door-pool-effect-list">{chips.map(chip => <span key={chip.key} title={chip.title}>
            <b>{chip.label}</b>{chip.hint && <em>{chip.hint}</em>}
          </span>)}</div>}
        </article>
      })}</div>
    </Section>}
    {!!points.length && <Section title="刷门时间轴" hint="DoorRefreshPoint -> SkillRefreshEffect" className="digitdoor-monster-section">
      <Chips items={format.getDigitDoorDoorRefreshChips(level)} />
      <div className="digitdoor-wave-table">
        <WaveHeader columns={['时间', '位置', '候选门池', '实体', '特殊字段']} />
        {points.map(point => {
          const options = format.getDigitDoorDoorEffectOptionChips(point)
          const special = format.getDigitDoorDoorSpecialEffectOptionChips(point)
          return <React.Fragment key={`${point.level}-${point.start_refresh_time}-${point.point_id}`}>
            <div className="digitdoor-wave-row"><strong>{point.start_refresh_time || '-'}s</strong>
              <span>{point.position_projection || point.side_label || '-'}</span>
              <span>{format.getDigitDoorDoorRefreshEffectText(point) || '-'}</span>
              <span>{format.getDigitDoorDoorRefreshStatsText(point) || '-'}</span>
              <span>{format.getDigitDoorDoorRefreshSpecialText(point) || '-'}</span>
            </div>
            {!!(options.length || special.length) && <div className="digitdoor-door-option-row">
              {options.map(chip => <span key={chip.key} className={chip.more ? 'more' : undefined} title={chip.title}>{chip.label}</span>)}
              {special.map(chip => <span key={chip.key} className={chip.more ? 'special more' : 'special'} title={chip.title}>{chip.label}</span>)}
            </div>}
          </React.Fragment>
        })}
      </div>
    </Section>}
  </>
}

function Monsters({ level }: { level: Level }) {
  const { points, monsters } = level.monster_refresh ?? {}
  if (!points?.length) return null
  return <Section title="怪物波次" hint="MonsterRefreshPoint -> MonsterGroup" className="digitdoor-monster-section">
    <Chips items={format.getDigitDoorMonsterRefreshChips(level)} />
    {!!monsters?.length && <div className="digitdoor-monster-card-grid">{monsters.map(monster => <article
      key={monster.monster_id || monster.name} className="digitdoor-monster-card">
      <strong>{monster.name || monster.text_name || `怪物 ${monster.monster_id}`}</strong>
      <small>{format.getDigitDoorMonsterCardMeta(monster)}</small>
      {monster.description && <p>{compactText(monster.description, 96)}</p>}
      {!!monster.default_skills?.length && <div className="digitdoor-monster-skill-list">{monster.default_skills.map(skill => {
        const hints = [
          ['', format.getDigitDoorMonsterSkillFlowHints(skill)], ['param', format.getDigitDoorMonsterSkillAccessorHints(skill)],
          ['projection', format.getDigitDoorMonsterSkillValueProjectionHints(skill)], ['buff', format.getDigitDoorMonsterSkillBuffHints(skill)],
          ['formula', format.getDigitDoorMonsterSkillBuffFormulaHints(skill)],
        ] as const
        return <span key={skill.id}><b>{format.getDigitDoorMonsterSkillTitle(skill)}</b> {format.getDigitDoorMonsterSkillMeta(skill)}
          {hints.flatMap(([style, values]) => values.map((hint, index) => <em key={`${style}-${index}`} className={style || undefined}>{hint}</em>))}
        </span>
      })}</div>}
    </article>)}</div>}
    <div className="digitdoor-wave-table">
      <WaveHeader columns={['波次', '怪物', '刷新', '属性', '技能']} />
      {points.map(point => <div className="digitdoor-wave-row" key={`${point.level}-${point.refresh_wave}-${point.id}`}>
        <strong>{point.refresh_wave || '-'}</strong><span>{format.getDigitDoorMonsterName(point)}</span>
        <span>{format.getDigitDoorMonsterTimingText(point) || '-'}</span><span>{format.getDigitDoorMonsterStatsText(point) || '-'}</span>
        <span>{format.getDigitDoorMonsterSkillText(point) || '-'}</span>
      </div>)}
    </div>
  </Section>
}

function LevelDetails({ detail, account }: { detail: Detail; account: ReactRouteServices['account'] }) {
  const { item, stage } = detail
  const title = format.getDigitDoorLevelTitle(item)
  const chapter = format.getDigitDoorStageName(stage)
  const [scope, setScope] = useState<HTMLElement | null>(null)
  const richText = useWikiDetailText(account, [title, item.recommend_tips])
  const terms = uniqueLabels([chapter, format.getDigitDoorLevelRewardTitlePlain(item),
    ...(item.reward_items ?? []).map(row => row.item?.name || row.id),
    ...(item.monster_refresh?.monsters ?? []).map(monster => monster.name || monster.monster_id)]).slice(0, 12)
  const fields = format.getDigitDoorLevelRawRows(item)
  return <div ref={setScope} className="wiki-rich-details digit-door-level-details">
    <header className="detail-head"><div className="reward-config-detail-badge">{item.stage || '关'}</div>
      <div className="detail-title"><h3>{title}</h3><div className="detail-meta">
        {chapter && <span>{chapter}</span>}<span>ID {item.id}</span>
        {!!item.layer && <span>第 {item.layer} 关</span>}{!!item.door_count && <span>{item.door_count} 个刷门点</span>}
      </div></div>
    </header>
    {!!terms.length && <div className="term-strip">{terms.map(term => <span key={term}>{term}</span>)}</div>}
    {(item.recommend_tips || item.reward_show_title) && <section className="object-section intro-section">
      <h4 dangerouslySetInnerHTML={{ __html: richText(format.getDigitDoorLevelRewardTitleRich(item) || '关卡概览') }} />
      {item.recommend_tips && <div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: richText(item.recommend_tips) }} />}
    </section>}
    <RewardList title="通关奖励" rows={item.reward_items} description />
    <RewardList title="章节预览奖励" rows={stage?.reward_items} />
    <Doors level={item} />
    <Monsters level={item} />
    {!!fields.length && <section className="object-section item-field-section"><h4>配置字段</h4><dl>
      {fields.map(row => <React.Fragment key={row.label}><dt>{row.label}</dt><dd>{row.value}</dd></React.Fragment>)}
    </dl></section>}
    <FanxiuResourceHover scope={scope} />
  </div>
}

export default function DigitDoorLevelCatalog(services: ReactRouteServices) {
  return <PagedWikiCatalog services={services} source={source} renderRow={row => <>
    <span className="reward-config-badge">{row.stage || '关'}</span>
    <span className="object-row-main"><span className="object-row-title">{format.getDigitDoorLevelTitle(row)}</span>
      <span className="object-row-meta">{format.getDigitDoorLevelMeta(row)}</span>
      <span className="object-row-preview">{compactText(row.reward_preview || row.recommend_tips, 108)}</span>
    </span>
  </>} renderDetail={detail => <LevelDetails detail={detail} account={services.account} />} />
}
