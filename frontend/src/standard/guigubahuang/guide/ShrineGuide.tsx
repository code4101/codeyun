import React, { useEffect, useState } from 'react'
import type { GuigubahuangGuide, XianCiShrine } from '@/api/guigubahuang'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'

export function ShrineGuide({ guide }: { guide: GuigubahuangGuide['xian_ci'] }) {
  const [selectedId, setSelectedId] = useState('nili')
  const [query, setQuery] = useState('')
  const [region, setRegion] = useState('')
  const [kind, setKind] = useState('')
  const regions = [...new Set(guide.shrines.map(shrine => shrine.region))]
  const kinds = [...new Set(guide.shrines.map(shrine => shrine.kind))]
  const needle = query.trim().toLowerCase()
  const filtered = guide.shrines.filter(shrine => (!region || region === shrine.region) && (!kind || kind === shrine.kind) && (
    !needle || [shrine.name, shrine.region, shrine.kind, shrine.unlock, ...shrine.immortals,
      ...shrine.rewards.flatMap(reward => [reward.name, reward.effect])].some(text => text.toLowerCase().includes(needle))
  ))
  const selected = filtered.find(shrine => shrine.id === selectedId) ?? filtered[0]

  useEffect(() => { if (selected) setSelectedId(selected.id) }, [selected])

  return <>
    <section className="rule-strip">{guide.rules.map(rule => <span key={rule}>{rule}</span>)}</section>
    <section className="shrine-section" aria-label="仙祠资料">
      <div className="filter-row">
        <input className="search-input" type="search" value={query} aria-label="搜索仙祠、仙人、仙法或效果"
          placeholder="搜索仙祠、仙人、仙法或效果" onChange={event => setQuery(event.target.value)} />
        <select aria-label="地区" value={region} onChange={event => setRegion(event.target.value)}>
          <option value="">全部地区</option>{regions.map(value => <option key={value}>{value}</option>)}
        </select>
        <select aria-label="仙法类型" value={kind} onChange={event => setKind(event.target.value)}>
          <option value="">全部类型</option>{kinds.map(value => <option key={value}>{value}</option>)}
        </select>
      </div>
      {selected ? <div className="shrine-layout">
        <CatalogViewport className="table-scroll shrine-list" label="仙祠列表"><table aria-label="仙祠列表">
          <thead><tr><th scope="col">仙祠</th><th scope="col">地区</th><th scope="col">仙人</th><th scope="col">类型</th></tr></thead>
          <tbody>{filtered.map(item => <tr key={item.id} className={selected.id === item.id ? 'selected' : ''} onClick={() => setSelectedId(item.id)}>
            <td><button type="button" className="guide-row-button" aria-pressed={selected.id === item.id} onClick={event => { event.stopPropagation(); setSelectedId(item.id) }}>{item.name}</button></td>
            <td>{item.region}</td><td>{item.immortals.join('、')}</td><td>{item.kind}</td>
          </tr>)}</tbody>
        </table></CatalogViewport>
        <ShrineDetail shrine={selected} />
      </div> : <p role="status">没有符合条件的仙祠</p>}
    </section>
  </>
}

function ShrineDetail({ shrine }: { shrine: XianCiShrine }) {
  return <article className="shrine-detail">
    <header><h2>{shrine.name}</h2><span>{shrine.region} · {shrine.immortals.join('、')}</span></header>
    <dl><dt>认可流程</dt><dd>{shrine.unlock}</dd></dl>
    <CatalogViewport label="仙法"><table className="reward-table" aria-label="仙法奖励">
      <thead><tr><th scope="col">仙法</th><th scope="col">本源仙力</th><th scope="col">效果</th></tr></thead>
      <tbody>{shrine.rewards.map(reward => <tr key={reward.name}><td>{reward.name}</td><td>{reward.cost ?? '—'}</td><td>{reward.effect}</td></tr>)}</tbody>
    </table></CatalogViewport>
  </article>
}
