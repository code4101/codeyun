import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { FanxiuGongfaLinkedItem } from '@/api/fanxiu/gongfa'
import { FanxiuLinkedItemChip } from '../FanxiuLinkedItemChip'
import './wikiGongfaControls.css'

interface Filter { value: string; change(value: string): void }
interface Mechanism {
  key: string
  name: string
  meta: string
  html: string
  tags: string[]
  links: { key: string; label: string; meta: string; title: string; disabled: boolean; open(): void }[]
  extra: number
}
interface GroupList<T> { loading: boolean; count: string; filter?: Filter; empty?: boolean; groups: T[] }
type Overview = GroupList<Mechanism> & { filter: Filter }
interface SpecialRow { key: string; title: string; tags: string[]; html: string }
interface RichSection { title: string; lines: { html: string; empty: boolean }[] }
interface Skill { key: string; title: string; meta: string; sections: RichSection[]; html: string }
interface ProgressionStage {
  key: string
  title: string
  hint: string
  merged: boolean
  badges: { key: string; label: string; html: string }[]
  attributes: { key: string; label: string; value: string }[]
  items: FanxiuGongfaLinkedItem[]
  sections: RichSection[]
  html: string
  feature?: { label: string; title: string; effects: string[]; html: string }
  faze?: { title: string; tips: { code?: string; text?: string }[] } | null
}

export type WikiGongfaOverviewView = Overview
export interface WikiGongfaDetailView {
  id: string
  name: string
  icon: string
  iconText: string
  quality: { title: string; html: string }
  meta: string
  timeline: string
  consume: FanxiuGongfaLinkedItem[]
  conditions: FanxiuGongfaLinkedItem[]
  terms: string[]
  hints: { key: string; title: string; label: string }[]
  introduction: string
  special?: { loading: boolean; count: string; summary?: string[];
    effects: SpecialRow[]; reasons: SpecialRow[]; stages: SpecialRow[] }
  staticDetail?: { loading: boolean; count: string; warnings: string[];
    rows: { key: string; state: string; title: string; meta: string; html: string }[] }
  formula?: GroupList<{ key: string; title: string; meta: string; html: string; tags: string[] }>
  mechanism?: GroupList<Mechanism>
  primary?: Skill
  secondary: Skill[]
  progression: { choices: { key: string; label: string }[]; value: string; change(key: string): void; stages: ProgressionStage[] }
  source: string
  catalog: string
}

function FilterInput({ filter, placeholder, className }: { filter: Filter; placeholder: string; className: string }) {
  const input = useRef<HTMLInputElement>(null)
  return <div className={`gongfa-filter ${className}`}>
    <svg className="gongfa-filter-icon" viewBox="0 0 1024 1024" aria-hidden="true">
      <path fill="currentColor" d="m795.904 750.72 124.992 124.928a32 32 0 0 1-45.248 45.248L750.656 795.904a416 416 0 1 1 45.248-45.248zM480 832a352 352 0 1 0 0-704 352 352 0 0 0 0 704" />
    </svg>
    <input ref={input} value={filter.value} onChange={event => filter.change(event.target.value)}
      placeholder={placeholder} aria-label={placeholder} />
    {filter.value && <button type="button" aria-label="清空筛选" onClick={() => { filter.change(''); input.current?.focus() }}>×</button>}
  </div>
}

function LinkingButtons({ value }: { value: Mechanism }) {
  return <>{value.links.map(link => <button key={link.key} type="button"
    className={`homemake-buff-link-chip${link.disabled ? '' : ' actionable'}`}
    disabled={link.disabled} title={link.title} onClick={event => { event.stopPropagation(); link.open() }}>
    <b>{link.label}</b><small>{link.meta}</small>
  </button>)}{value.extra > 0 && <em>+{value.extra}</em>}</>
}

export function WikiGongfaOverview({ view }: { view: Overview }) {
  return <section className="homemake-overview">
    <div className="homemake-overview-head">
      <h3>仙书机制总览</h3>
      {(view.count || view.loading) && <span>{view.count || '解析中'}</span>}
      <FilterInput filter={view.filter} className="homemake-overview-filter" placeholder="筛机制 / 功法 / 技能" />
    </div>
    {view.loading ? <div className="homemake-overview-loading">正在读取机制分组...</div>
      : view.groups.length ? <div className="homemake-overview-list">
        {view.groups.map(group => <article key={group.key} className="homemake-overview-row">
          <div className="homemake-overview-main">
            <div className="homemake-overview-title"><strong>{group.name}</strong>{group.meta && <span>{group.meta}</span>}</div>
            <div className="homemake-overview-desc" dangerouslySetInnerHTML={{ __html: group.html }} />
            <div className="homemake-overview-meta">{group.tags.map(tag => <span key={tag}>{tag}</span>)}</div>
          </div>
          {group.links.length > 0 && <div className="homemake-overview-links"><LinkingButtons value={group} /></div>}
        </article>)}
      </div> : <div className="homemake-overview-empty">没有匹配机制</div>}
  </section>
}

function SectionHeading({ title, count, loading }: { title: string; count: string; loading: boolean }) {
  return <div className="section-row"><h4>{title}</h4>
    {(count || loading) && <span className="section-count">{count || '解析中'}</span>}
  </div>
}

function SpecialRows({ kind, rows }: { kind: 'panel' | 'reason' | 'stage'; rows: SpecialRow[] }) {
  if (!rows.length) return null
  return <div className={`special-faze-${kind}-list`}>
    {rows.map(row => <article key={row.key} className={`special-faze-${kind}`}>
      <div className={`special-faze-${kind}-head`}><strong>{row.title}</strong>
        {row.tags.map(tag => <span key={tag}>{tag}</span>)}
      </div>
      {row.html && <div className="special-faze-text" dangerouslySetInnerHTML={{ __html: row.html }} />}
    </article>)}
  </div>
}

function FormulaSection({ value }: { value: NonNullable<WikiGongfaDetailView['formula']> }) {
  return <section className="object-section homemake-formula-section">
    <SectionHeading title="仙书公式" count={value.count} loading={value.loading} />
    {value.filter && <FilterInput filter={value.filter} className="homemake-formula-filter" placeholder="筛公式 / 机制 / Buff" />}
    {value.loading && <div className="homemake-static-loading">正在读取公式目录...</div>}
    {value.groups.length ? <div className="homemake-formula-list">
      {value.groups.map(group => <article className="homemake-formula-row" key={group.key}>
        <div className="homemake-formula-head"><strong>{group.title}</strong>{group.meta && <span>{group.meta}</span>}</div>
        <div className="homemake-formula-text" dangerouslySetInnerHTML={{ __html: group.html }} />
        {group.tags.length > 0 && <div className="homemake-formula-tags">{group.tags.map(tag => <span key={tag}>{tag}</span>)}</div>}
      </article>)}
    </div> : value.empty && <div className="homemake-buff-empty">没有匹配公式</div>}
  </section>
}

function MechanismSection({ value }: { value: NonNullable<WikiGongfaDetailView['mechanism']> }) {
  return <section className="object-section homemake-buff-section">
    <SectionHeading title="仙书机制" count={value.count} loading={value.loading} />
    {value.filter && <FilterInput filter={value.filter} className="homemake-buff-filter" placeholder="筛机制 / 技能 / 标签" />}
    {value.loading && <div className="homemake-static-loading">正在读取机制分组...</div>}
    {value.groups.length ? <div className="homemake-buff-list">
      {value.groups.map(group => <article key={group.key} className="homemake-buff-row">
        <div className="homemake-buff-main">
          <div className="homemake-buff-head"><strong>{group.name}</strong>{group.meta && <span>{group.meta}</span>}</div>
          <div className="homemake-buff-desc" dangerouslySetInnerHTML={{ __html: group.html }} />
          {group.tags.length > 0 && <div className="homemake-buff-tags">{group.tags.map(tag => <span key={tag}>{tag}</span>)}</div>}
        </div>
        {group.links.length > 0 && <div className="homemake-buff-links"><LinkingButtons value={group} /></div>}
      </article>)}
    </div> : value.empty && <div className="homemake-buff-empty">没有匹配机制</div>}
  </section>
}

function RichBlocks({ sections, prefix }: { sections: RichSection[]; prefix: string }) {
  return <>{sections.map((section, index) => <div key={index} className={`${prefix}-block`}>
    {section.title && <div className={`${prefix}-title`} dangerouslySetInnerHTML={{ __html: section.title }} />}
    {section.lines.length > 0 && <div className={`${prefix}-body`}>
      {section.lines.map((line, index) => <p key={index} className={line.empty ? 'empty' : undefined}
        dangerouslySetInnerHTML={{ __html: line.html }} />)}
    </div>}
  </div>)}</>
}

function InheritanceBadge({ badge }: { badge: ProgressionStage['badges'][number] }) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLSpanElement>(null)
  const tooltip = useRef<HTMLDivElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const id = useId()
  function schedule(show: boolean) {
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setOpen(show), show ? 120 : 90)
  }
  useEffect(() => () => window.clearTimeout(timer.current), [])
  useLayoutEffect(() => {
    if (!open || !root.current || !tooltip.current) return
    const anchor = root.current.getBoundingClientRect()
    const popup = tooltip.current
    const above = anchor.top - popup.offsetHeight - 11
    popup.style.left = `${Math.max(8, Math.min(anchor.left, innerWidth - popup.offsetWidth - 8))}px`
    popup.style.top = `${above >= 8 ? above : anchor.bottom + 11}px`
    popup.dataset.side = above >= 8 ? 'top' : 'bottom'
    const close = () => setOpen(false)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => { window.removeEventListener('scroll', close, true); window.removeEventListener('resize', close) }
  }, [open])
  return <span ref={root} className="inherit-badge" tabIndex={0} aria-describedby={open ? id : undefined}
    onPointerEnter={() => schedule(true)} onPointerLeave={() => schedule(false)}
    onFocus={() => schedule(true)} onBlur={() => schedule(false)}
    onKeyDown={event => { if (event.key === 'Escape') { window.clearTimeout(timer.current); setOpen(false) } }}>
    {badge.label}
    {open && createPortal(<div id={id} ref={tooltip} role="tooltip" className="fanxiu-inherit-tooltip gongfa-inherit-popup"
      onPointerEnter={() => window.clearTimeout(timer.current)} onPointerLeave={() => schedule(false)}>
      <div className="inherit-tooltip-content" dangerouslySetInnerHTML={{ __html: badge.html }} />
    </div>, document.body)}
  </span>
}

function ProgressionSection({ value }: { value: WikiGongfaDetailView['progression'] }) {
  const group = useId()
  if (!value.choices.length) return null
  return <section className="object-section">
    <div className="section-row"><h4>进阶链</h4>
      <div className="gongfa-progression-choices" role="radiogroup" aria-label="进阶类型">
        {value.choices.map(choice => <label key={choice.key} className={choice.key === value.value ? 'selected' : undefined}>
          <input type="radio" name={group} checked={choice.key === value.value} onChange={() => value.change(choice.key)} />
          <span>{choice.label}</span>
        </label>)}
      </div>
    </div>
    <div className="progression-list">
      {value.stages.map(stage => <article key={stage.key} className={`progression-item${stage.merged ? ' merged' : ''}`}>
        <div className="progression-title"><div className="progression-title-main">
          <strong title={stage.hint}>{stage.title}</strong>
          {stage.badges.length > 0 && <span className="inherit-strip">
            {stage.badges.map(badge => <InheritanceBadge key={badge.key} badge={badge} />)}
          </span>}
        </div></div>
        {stage.attributes.length > 0 && <div className="attr-strip">{stage.attributes.map(attr =>
          <span key={attr.key}><b>{attr.label}</b>{' '}{attr.value}</span>)}</div>}
        {stage.items.length > 0 && <div className="linked-item-strip progression-items">
          {stage.items.map(item => <FanxiuLinkedItemChip compact item={item} key={`${item.id}-${item.count}`} />)}
        </div>}
        {stage.sections.length ? <div className="progression-section-list">
          <RichBlocks sections={stage.sections} prefix="progression-section" />
        </div> : stage.html && <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: stage.html }} />}
        {stage.feature && <div className="feature-link">
          <div className="feature-link-title"><span>{stage.feature.label}</span><strong>{stage.feature.title}</strong></div>
          {stage.feature.effects.length ? <div className="feature-effects">
            {stage.feature.effects.map(effect => <span key={effect}>{effect}</span>)}
          </div> : stage.feature.html && <div className="feature-static-text" dangerouslySetInnerHTML={{ __html: stage.feature.html }} />}
        </div>}
        {stage.faze && <div className="faze-resource">
          <div className="faze-title"><span>{stage.faze.title}</span></div>
          {stage.faze.tips.length > 0 && <div className="faze-tips">
            {stage.faze.tips.map(tip => <span key={`${tip.code}-${tip.text}`}>{tip.code && <b>{tip.code}</b>}{' '}{tip.text}</span>)}
          </div>}
        </div>}
      </article>)}
    </div>
  </section>
}

export default function WikiGongfaDetail({ view }: { view: WikiGongfaDetailView }) {
  const { special, staticDetail, primary, secondary } = view
  return <>
    <section className="detail-head">
      <div className="object-icon">
        <span className="icon-fallback">{view.iconText}</span>
        {view.icon && <img src={view.icon} alt={view.name}
          onLoad={({ currentTarget }) => { currentTarget.style.display = ''; currentTarget.parentElement?.classList.add('icon-loaded') }}
          onError={({ currentTarget }) => { currentTarget.style.display = 'none'; currentTarget.parentElement?.classList.remove('icon-loaded') }} />}
      </div>
      <div className="detail-title">
        <h3>{view.name}</h3>
        <div className="detail-meta">
          <span>{`ID ${view.id}`}</span>
          <span className="quality-label" title={view.quality.title} dangerouslySetInnerHTML={{ __html: view.quality.html }} />
          {view.meta && <span>{view.meta}</span>}{view.timeline && <span>{view.timeline}</span>}
        </div>
      </div>
    </section>
    {view.consume.length + view.conditions.length > 0 && <div className="linked-item-strip detail-items">
      {view.consume.map(item => <FanxiuLinkedItemChip key={`consume-${item.id}-${item.count}`} item={item} />)}
      {view.conditions.map(item => <FanxiuLinkedItemChip key={`show-${item.id}-${item.count}`} item={item} muted />)}
    </div>}
    {view.terms.length > 0 && <div className="term-strip">{view.terms.map(term => <span key={term}>{term}</span>)}</div>}
    {view.hints.length > 0 && <div className="time-hint-strip"><strong>时间线索</strong>
      {view.hints.map(hint => <span key={hint.key} title={hint.title}>{hint.label}</span>)}
    </div>}
    {view.introduction && <section className="object-section intro-section">
      <h4>简介</h4><div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: view.introduction }} />
    </section>}
    {special && <section className="object-section special-faze-section">
      <SectionHeading title="特殊法则" count={special.count} loading={special.loading} />
      {special.loading && <div className="homemake-static-loading">正在读取法则目录...</div>}
      {special.summary && <div className="special-faze-summary">
        {special.summary.map(text => <span key={text}>{text}</span>)}
      </div>}
      <SpecialRows kind="panel" rows={special.effects} /><SpecialRows kind="reason" rows={special.reasons} />
      <SpecialRows kind="stage" rows={special.stages} />
    </section>}
    {staticDetail && <section className="object-section homemake-static-section">
      <SectionHeading title="功法效果" count={staticDetail.count} loading={staticDetail.loading} />
      {staticDetail.loading && <div className="homemake-static-loading">正在读取静态配置...</div>}
      {staticDetail.warnings.length > 0 && <div className="homemake-static-warnings">
        {staticDetail.warnings.map(text => <span key={text}>{text}</span>)}
      </div>}
      {staticDetail.rows.length > 0 && <div className="homemake-static-list">
        {staticDetail.rows.map(row => <article key={row.key} className={`homemake-static-row state-${row.state}`}>
          <div className="homemake-static-label"><strong>{row.title}</strong>{row.meta && <span>{row.meta}</span>}</div>
          <div className="homemake-static-text" dangerouslySetInnerHTML={{ __html: row.html }} />
        </article>)}
      </div>}
    </section>}
    {view.formula && <FormulaSection value={view.formula} />}
    {view.mechanism && <MechanismSection value={view.mechanism} />}
    {primary && <section className="object-section">
      <h4>{primary.title}</h4>{primary.meta && <div className="skill-meta">{primary.meta}</div>}
      {primary.sections.length ? <div className="rich-section-list skill-section-list">
        <RichBlocks sections={primary.sections} prefix="rich-section" />
      </div> : <div className="game-rich-text" dangerouslySetInnerHTML={{ __html: primary.html }} />}
    </section>}
    {secondary.length > 0 && <section className="object-section"><h4>其他技能 / 效果</h4>
      <div className="skill-list">{secondary.map(skill => <article key={skill.key} className="skill-item">
        <div className="skill-item-head"><strong>{skill.title}</strong><span>{skill.meta}</span></div>
        {skill.sections.length ? <div className="rich-section-list compact">
          <RichBlocks sections={skill.sections} prefix="rich-section" />
        </div> : <div className="plain-rich-text compact" dangerouslySetInnerHTML={{ __html: skill.html }} />}
      </article>)}</div>
    </section>}
    <ProgressionSection value={view.progression} />
    <details className="source-details">
      <summary>配置来源</summary>
      <dl><dt>功法 ID</dt><dd>{view.id}</dd><dt>配置行</dt><dd>{view.source}</dd><dt>目录</dt><dd>{view.catalog}</dd></dl>
    </details>
  </>
}
