import React, { type CSSProperties } from 'react'
import type { FanxiuMagicTreasureItem } from '@/api/fanxiu/inventory'
import { qualityColor } from './treasurePresentation'

export function TreasureTable({ items, selected, select }: {
  items: FanxiuMagicTreasureItem[]; selected?: string; select: (id: string) => void
}) {
  return <table className="compact-table" aria-label="法宝">
    <thead><tr>{['编号', '法宝', '分类', '定位', '阶数', '神炼'].map(title => <th key={title} scope="col">{title}</th>)}</tr></thead>
    <tbody>{items.map((item, index) => <tr key={item.id}
      className={item.id === selected ? 'is-current-treasure' : !item.owned ? 'is-unowned-treasure' : ''}
      onClick={() => select(item.id)}>
      <td>{index + 1}</td>
      <td><button type="button" className="treasure-name"
        style={{ '--treasure-quality-color': qualityColor(item) } as CSSProperties}
        title={item.catalog_quality_name || item.name} aria-pressed={item.id === selected}>{item.name}</button></td>
      <td>{item.category}</td><td>{item.type}</td><td>{item.rank} 阶</td>
      <td>{item.shenlian_gradients.some(gradient => gradient.level > 0)
        ? <ShenlianFraction level={item.wujing_level} /> : '无'}</td>
    </tr>)}</tbody>
  </table>
}

function ShenlianFraction({ level }: { level: number }) {
  const nodes = Math.max(0, Math.trunc(Number(level) || 0))
  const whole = Math.floor(nodes / 9)
  const numerator = nodes % 9
  const label = `神炼 ${whole ? `${whole} ` : ''}${numerator}／9`
  return <span className="shenlian-mixed-number" aria-label={label} title={`神炼节点等级 ${level}`}>
    {whole > 0 && <span aria-hidden="true">{whole}</span>}
    <span className="stacked-fraction" aria-hidden="true"><span>{numerator}</span><span>9</span></span>
  </span>
}
