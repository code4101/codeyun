import React from 'react'
import type { FanxiuMagicTreasureItem } from '@/api/fanxiu/inventory'
import { FanxiuGameRichText } from '../components/FanxiuGameRichText'
import { qualityColor, visibleUpgradeEffects } from './treasurePresentation'

function trendClasses(active: boolean, current: boolean) {
  return [active && 'is-active', current && 'is-current'].filter(Boolean).join(' ')
}

export function TreasureDetails({ item }: { item: FanxiuMagicTreasureItem }) {
  const upgrades = visibleUpgradeEffects(item)
  const gradients = item.shenlian_gradients.filter(gradient => gradient.level > 0)
  const catalog = item.catalog_item_id ? new URLSearchParams({
    tab: 'item', id: String(item.catalog_item_id),
  }) : null

  return <>
    <header className="detail-heading">
      <h2>{item.name}</h2>
      {item.catalog_quality_name && <span className="catalog-quality" style={{ color: qualityColor(item) }}>{item.catalog_quality_name}</span>}
      {catalog && <a className="catalog-link" href={`/fanxiu/wiki?ui=1&${catalog}`} target="_blank" rel="noopener">查看完整图鉴</a>}
    </header>
    {item.catalog_description && <section className="catalog-summary"><p>{item.catalog_description}</p></section>}
    <section className="progression-section">
      <div className="progression-title"><h3>升阶效果</h3><span>{item.rank}阶</span></div>
      {upgrades.length ? <ol className="progression-list upgrade-effect-list">
        {upgrades.map(effect => <li key={effect.stage} className={trendClasses(effect.stage <= item.rank, effect.stage === item.rank)}>
          <strong className="progression-level">{effect.stage} 阶</strong>
          <p><FanxiuGameRichText text={effect.description} segments={effect.segments} /></p>
        </li>)}
      </ol> : <p className="muted">该法宝暂未读取到升阶效果</p>}
    </section>
    {gradients.length > 0 && <section className="progression-section">
      <div className="progression-title"><h3>神炼效果</h3><span>{item.wujing_level}炼</span></div>
      <ol className="progression-list">
        {gradients.map(gradient => <li key={`${gradient.pin}-${gradient.level}`} className={trendClasses(gradient.active, gradient.current)}>
          <strong className="progression-level">{gradient.pin_label || `${gradient.pin}炼`}</strong>
          <div className="progression-copy">
            {gradient.skill_name && <span className="skill-name">{gradient.skill_name}</span>}
            {gradient.summary_description && <p><FanxiuGameRichText text={gradient.summary_description}
              segments={gradient.summary_segments} /></p>}
            {gradient.effect_description && <p><FanxiuGameRichText text={gradient.effect_description}
              segments={gradient.effect_segments} /></p>}
            {!gradient.summary_description && !gradient.effect_description && <p className="muted">{gradient.unlock_label || '暂无效果描述'}</p>}
          </div>
          <span className="node-level">Lv.{gradient.level}</span>
        </li>)}
      </ol>
    </section>}
  </>
}
