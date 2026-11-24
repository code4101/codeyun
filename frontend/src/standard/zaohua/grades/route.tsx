import React, { type CSSProperties } from 'react'
import '../catalog-inspector.css'
import './grades.css'

const tiers = [
  { range: '1–3', realm: '炼气期', categories: ['黄阶', '法器', '一阶'], color: '#7f878c' },
  { range: '4–6', realm: '筑基期', categories: ['玄阶', '灵器', '二阶'], color: '#2f8798' },
  { range: '7–9', realm: '结丹期', categories: ['地阶', '道器', '三阶'], color: '#7449a8' },
  { range: '10–12', realm: '元婴期', categories: ['天阶', '灵宝', '四阶'], color: '#b56b24' },
  { range: '13–15', realm: '化神期', categories: ['灵阶', '玄宝', '五阶'], color: '#a62f46' },
]

export default function ZaohuaGradeReference() {
  return <section className="grade-reference-page zaohua-catalog-page" aria-labelledby="grade-reference-title">
    <header>
      <h1 id="grade-reference-title">造化仙缘 · 品阶对照</h1>
      <p>不同类别共用同一套 1–15 档品阶权重；可按境界每提升一阶开放三档，作为自我限制参考。</p>
    </header>
    <div className="grade-reference-scroll" role="region" aria-label="品阶对照表" tabIndex={0}>
      <div className="grade-reference-track">
        <table aria-labelledby="grade-reference-title">
          <thead><tr>{['档位', '建议境界', '功法、术法', '装备', '丹药、材料'].map(label =>
            <th key={label} scope="col">{label}</th>,
          )}</tr></thead>
          <tbody>{tiers.map(tier => <tr key={tier.range} style={{ '--tier-color': tier.color } as CSSProperties}>
            <th scope="row">{tier.range}</th>
            <td><strong>{tier.realm}</strong></td>
            {tier.categories.map(category => <td key={category}>
              <strong>{category}</strong><span>下 / 中 / 上品</span>
            </td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </div>
    <p className="grade-reference-footnote">化神以上仍以第 15 档为上限。本表是自我限制建议，并非游戏原生使用条件。</p>
  </section>
}
