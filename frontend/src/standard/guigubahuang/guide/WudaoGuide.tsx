import React, { useState } from 'react'
import type { GuigubahuangGuide } from '@/api/guigubahuang'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { changeSoul, modifierText, parameters, previewDomain, readSouls, soulsKey } from './wudao'

const levels = ['零', '一', '二', '三']

export function WudaoGuide({ guide }: { guide: GuigubahuangGuide['wudao'] }) {
  const attributes = guide.attributes.map(item => item.name)
  const [souls, setSouls] = useState(() => readSouls(attributes))
  const [selectedId, setSelectedId] = useState('fire')
  const selected = guide.attributes.find(item => selectedId === item.id) ?? guide.attributes[0]
  const { field, domains } = previewDomain(guide, souls)

  function selectElement(row: number, slot: number, value: string) {
    const next = souls.map((soul, index) => row === index ? changeSoul(soul, slot, value) : soul)
    setSouls(next)
    try { localStorage.setItem(soulsKey, JSON.stringify(next)) } catch { /* Keep the draft in this view. */ }
  }

  return <>
    <section className="rule-strip">{guide.rules.map(rule => <span key={rule}>{rule}</span>)}</section>
    <section className="planner-section" aria-labelledby="soul-title">
      <h2 id="soul-title">道魂组合</h2>
      <div className="soul-rows">{souls.map((soul, row) => <div className="soul-row" key={row}>
        <strong>道魂 {row + 1}</strong>
        {soul.map((name, slot) => <select key={slot} value={name} aria-label={`道魂${row + 1}${slot ? `副属性${slot}` : '主属性'}`}
          onChange={event => selectElement(row, slot, event.target.value)}>
          {attributes.map(attribute => <option key={attribute} value={attribute}>{slot ? '副' : '主'} · {attribute}</option>)}
        </select>)}
      </div>)}</div>
      <div className="preview-line" aria-live="polite">
        <span className="domain-result">{domains.map(([name, level]) => <b key={name}>{name}{levels[level]}重</b>)}</span>
        {parameters.map(([key, label, , unit]) => <span key={key}>{label} {field[key]}{unit}</span>)}
      </div>
    </section>
    <section className="atlas-section" aria-labelledby="attribute-title">
      <h2 id="attribute-title">属性与领域效果</h2>
      <div className="attribute-layout">
        <CatalogViewport label="属性" className="table-scroll"><table className="attribute-table" aria-label="属性与领域效果">
          <thead><tr><th scope="col">属性</th><th scope="col">领域参数</th></tr></thead>
          <tbody>{guide.attributes.map(item => <tr key={item.id} className={selected?.id === item.id ? 'selected' : ''} onClick={() => setSelectedId(item.id)}>
            <td><button type="button" className="guide-row-button" aria-pressed={selected?.id === item.id} onClick={event => { event.stopPropagation(); setSelectedId(item.id) }}>
              <span className="attribute-dot" style={{ background: item.color }} />{item.name}</button></td><td>{modifierText(item)}</td>
          </tr>)}</tbody>
        </table></CatalogViewport>
        {selected && <div className="domain-detail">
          <h3><span className="attribute-dot" style={{ background: selected.color }} />{selected.name}领域</h3>
          <ol>{selected.levels.map((effect, index) => <li key={index}><b>{levels[index + 1]}重</b><span>{effect}</span></li>)}</ol>
        </div>}
      </div>
    </section>
  </>
}
