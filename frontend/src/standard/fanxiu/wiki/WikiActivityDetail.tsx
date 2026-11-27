import React, { Fragment, lazy, Suspense } from 'react'
import type { FanxiuGongfaLinkedItem } from '@/api/fanxiu/gongfa'
import { FanxiuLinkedItemChip } from '../FanxiuLinkedItemChip'
import type { ActivityNotePanelProps } from './ActivityNotePanel'

const ActivityNotePanel = lazy(() => import('./ActivityNotePanel').then(module => ({ default: module.ActivityNotePanel })))

interface LabeledValue { label: string; value: string; raw?: string; key?: string }
interface Hint { key: string; text: string; title?: string }
interface Challenge {
  key: string
  title: string
  count: string
  summary: string
  stage: string
  rarity: { key: string; icon: string; name: string; title: string; count: string; meta: string; href: string;
    selected: boolean; select(): void }[]
  levels: { key: string; title: string; meta: string; clear: string; find: string }[]
}

interface GiftValue {
  key: string
  title: string
  priceText: string
  quantityText: string
  unitPriceText: string
  limitText: string
  cumulativeText: string
}

interface RewardRow {
  key: string
  title: string
  meta: string
  costs: string[]
  items: FanxiuGongfaLinkedItem[]
  raw: string
}

interface Reward {
  key: string
  title: string
  count: number
  gifts: GiftValue[]
  content: { kind: 'ordinary'; rows: RewardRow[] } | {
    kind: 'rank'; captured: number; self: string; gatekeeper: string
    rows: { key: string; title: string; capture: string; missing: boolean; progress: string;
      items: (FanxiuGongfaLinkedItem & { delta_value?: string | number })[] }[]
  }
}

export interface WikiActivityDetailView {
  id: string
  name: string
  iconText: string
  iconUrl: string
  stale: boolean
  metadata: { key: string; label: string }[]
  terms: string[]
  strips: { label: string; hints: Hint[] }[]
  note: ActivityNotePanelProps
  introduction: { label: string; html: string }[]
  timings: LabeledValue[]
  entrance: LabeledValue[]
  challenges: Challenge[]
  rewards: Reward[]
  fields: LabeledValue[]
  source: string
  catalog: string
}

function FieldSection({ title, rows, showRaw }: { title: string; rows: LabeledValue[]; showRaw?: boolean }) {
  if (!rows.length) return null
  return <section className={`object-section${showRaw ? '' : ' item-field-section'}`}>
    <h4>{title}</h4>
    <dl className="object-field-list">
      {rows.map(row => <Fragment key={row.key ?? row.label}>
        <dt>{row.label}</dt><dd title={showRaw ? row.raw || row.value : undefined}>{row.value}</dd>
      </Fragment>)}
    </dl>
  </section>
}

function ChallengeSection({ value }: { value: Challenge }) {
  return <section className="object-section activity-challenge-section">
    <div className="section-row"><h4>{value.title}</h4><span className="section-count">{value.count}</span></div>
    {value.rarity.length > 0 && <div className="activity-challenge-rarity-table">
      {value.rarity.map(item => <a key={item.key} href={item.href} role="button" tabIndex={0}
        className={`activity-challenge-rarity-card${item.selected ? ' active' : ''}`}
        onClick={event => { if (!event.ctrlKey && !event.metaKey) { event.preventDefault(); item.select() } }}
        onKeyDown={event => {
          if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); item.select() }
        }}>
        <span className="activity-challenge-rarity-icon">{item.icon && <img src={item.icon} alt={item.name} loading="lazy"
          onLoad={event => { event.currentTarget.style.display = '' }}
          onError={event => { event.currentTarget.style.display = 'none' }} />}</span>
        <span className="activity-challenge-rarity-copy">
          <span className="activity-challenge-rarity-title"><strong>{item.title}</strong><em>{item.count}</em></span>
          <small>{item.meta}</small>
        </span>
      </a>)}
    </div>}
    {value.summary && <div className="activity-challenge-threshold-summary">{value.summary}</div>}
    {value.stage && <div className="activity-challenge-stage-strip"><span>{value.stage}</span></div>}
    <details className="activity-challenge-details">
      <summary><span>关卡明细</span><small>{value.levels.length} 关</small></summary>
      <div className="activity-challenge-table">
        <div className="activity-challenge-row head"><span>关卡</span><span>通关奖励</span><span>探索奖励</span></div>
        {value.levels.map(level => <div key={level.key} className="activity-challenge-row">
          <div className="activity-challenge-level"><strong>{level.title}</strong><small>{level.meta}</small></div>
          <div>{level.clear}</div><div>{level.find}</div>
        </div>)}
      </div>
    </details>
  </section>
}

function RewardSection({ value }: { value: Reward }) {
  const { content } = value
  return <section className="object-section">
    <div className="section-row"><h4>{value.title}</h4><span className="section-count">{value.count} 条</span></div>
    {value.gifts.length > 0 && <div className="activity-gift-value-table-wrap">
      <table className="activity-gift-value-table">
        <thead><tr><th>礼包</th><th>价格</th><th>数量</th><th>性价比</th><th>限购</th><th>买满累计（抽/元）</th></tr></thead>
        <tbody>{value.gifts.map(gift => <tr key={gift.key}>
          <td>{gift.title}</td><td>{gift.priceText}</td><td>{gift.quantityText}</td>
          <td>{gift.unitPriceText}</td><td>{gift.limitText}</td><td>{gift.cumulativeText}</td>
        </tr>)}</tbody>
      </table>
    </div>}
    {content.kind === 'rank' ? <div className="activity-rank-delta-table">
      <div className="activity-rank-delta-row head"><span>档位</span><span>升档增量</span></div>
      <div className="activity-rank-capture-summary">
        <span>{`已捕捉 ${content.captured} / ${content.rows.length} 个档位守门员`}</span>
        {content.self && <span>{content.self}</span>}{content.gatekeeper && <span>{content.gatekeeper}</span>}
      </div>
      {content.rows.map(row => <div key={row.key} className="activity-rank-delta-row">
        <div className="activity-rank-delta-title">
          <strong>{row.title}</strong>
          {row.capture && <small className={row.missing ? 'missing' : undefined}>{row.capture}</small>}
          {row.progress && <small className="progress">{row.progress}</small>}
        </div>
        <div className="activity-rank-delta-items linked-item-strip progression-items">
          {row.items.map(item => {
            const delta = Number(item.delta_value || 0)
            return <FanxiuLinkedItemChip key={`${item.id}-${item.count}`} item={item}
              className={`activity-rank-delta-chip${delta < 0 ? ' negative' : delta > 0 ? ' positive' : ''}`}
              compact plainCount disableHover muted={delta < 0} />
          })}
          {!row.items.length && <span className="activity-rank-delta-empty">无变化</span>}
        </div>
      </div>)}
    </div> : <div className="skill-list activity-reward-list">
      {content.rows.map(row => <article key={row.key} className="skill-item activity-reward-row">
        <div className="skill-item-head"><strong>{row.title}</strong><span>{row.meta}</span></div>
        {row.costs.length > 0 && <div className="feature-effects">
          {row.costs.map(cost => <span key={cost}>消耗 {cost}</span>)}
        </div>}
        {row.items.length > 0 && <div className="linked-item-strip progression-items">
          {row.items.map(item => <FanxiuLinkedItemChip key={`${item.id}-${item.count}`} item={item} compact />)}
        </div>}
        {row.raw && <div className="feature-static-text activity-raw-reward">{row.raw}</div>}
      </article>)}
    </div>}
  </section>
}

export default function WikiActivityDetail({ view }: { view: WikiActivityDetailView }) {
  return <>
    <section className={`detail-head${view.stale ? ' stale' : ''}`}>
      <div className="object-icon">
        <span className="icon-fallback">{view.iconText}</span>
        {view.iconUrl && <img src={view.iconUrl} alt={view.name}
          onLoad={({ currentTarget }) => { currentTarget.style.display = ''; currentTarget.parentElement?.classList.add('icon-loaded') }}
          onError={({ currentTarget }) => { currentTarget.style.display = 'none'; currentTarget.parentElement?.classList.remove('icon-loaded') }} />}
      </div>
      <div className="detail-title">
        <h3>{view.name}</h3>
        <div className="detail-meta">
          <span>ID {view.id}</span>
          {view.metadata.map(item => <span key={item.key}>{item.label}</span>)}
          {view.stale && <span className="stale-badge">旧版保留</span>}
        </div>
      </div>
    </section>
    {view.terms.length > 0 && <div className="term-strip">{view.terms.map(term => <span key={term}>{term}</span>)}</div>}
    {view.strips.map(strip => strip.hints.length > 0 && <div className="time-hint-strip" key={strip.label}>
      <strong>{strip.label}</strong>
      {strip.hints.map(hint => <span key={hint.key} title={hint.title}>{hint.text}</span>)}
    </div>)}
    <section className="object-section activity-note-section">
      <Suspense fallback={null}><ActivityNotePanel key={view.id} {...view.note} /></Suspense>
    </section>
    {view.introduction.length > 0 && <section className="object-section intro-section">
      <div className="activity-text-list">{view.introduction.map(row => <article key={row.label}>
        <h4>{row.label}</h4><div className="plain-rich-text" dangerouslySetInnerHTML={{ __html: row.html }} />
      </article>)}</div>
    </section>}
    <FieldSection title="时程 / 条件" rows={view.timings} showRaw />
    <FieldSection title="入口功能" rows={view.entrance} />
    {view.challenges.map(challenge => <ChallengeSection key={challenge.key} value={challenge} />)}
    {view.rewards.map(reward => <RewardSection key={reward.key} value={reward} />)}
    <FieldSection title="字段" rows={view.fields} />
    <details className="source-details">
      <summary>来源</summary>
      <dl><dt>活动 ID</dt><dd>{view.id}</dd><dt>配置行</dt><dd>{view.source}</dd><dt>目录</dt><dd>{view.catalog}</dd></dl>
    </details>
  </>
}
