import React from 'react'
import { pokemonTcgImageUrl, type PokemonTcgCard } from '@/api/pokemonTcg'

export function CardDetail({ card }: { card: PokemonTcgCard }) {
  const zh = card.zh
  const title = zh?.display_title || card.display_title
  const type = zh?.color || card.color || '无属性'
  const basic = [zh?.official_name || card.official_name, zh?.hp_text || `${card.hp} HP`, type].filter(Boolean).join(' · ')
  return <aside className="detail" aria-label="卡牌详情">
    <div className="detail-content">
      <img className="detail-image" src={pokemonTcgImageUrl(card)} alt={title} />
      <div className="detail-body">
        <h2>{title}</h2>
        <dl>
          <dt>卡包</dt><dd>{zh?.set_name || card.set_name} #{card.official_number}/{card.official_total}</dd>
          <dt>基本</dt><dd>{basic}</dd>
          <dt>属性</dt><dd>{type}</dd>
          <dt>阶段</dt><dd>{zh?.stage || card.stage || '—'}</dd>
          <dt>招式</dt><dd>{zh?.attacks_text || card.attacks_text || '—'}</dd>
          <dt>弱点 / 抵抗 / 撤退</dt>
          <dd>{zh?.weakness_text || card.weakness_text || '—'} / {zh?.resistance_text || card.resistance_text || '—'} / {zh?.retreat_cost ?? card.retreat_cost ?? '—'}</dd>
          <dt>稀有度 / 日期</dt><dd>{zh?.rarity || card.rarity || '—'} · {zh?.release_date_text || card.release_date_text || '—'}</dd>
          <dt>插画</dt><dd>{zh?.illustrator_text || card.illustrator_text || '—'}</dd>
          <dt>图鉴文本</dt><dd>{zh?.flavor_text || card.flavor_text || '—'}</dd>
        </dl>
        <a href={card.source_url} target="_blank" rel="noreferrer">PkmnCards</a>
      </div>
    </div>
  </aside>
}
