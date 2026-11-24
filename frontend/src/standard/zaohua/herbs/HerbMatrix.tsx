import React, { type CSSProperties } from 'react'
import type { ZaohuaHerb } from '@/api/zaohua'
import { CatalogScroll } from '../components/CatalogScroll'
import { GradeMeter } from '../components/GradeMeter'
import { buildMatrixRows, matrixColumns, matrixPriceColumns, matrixPriceEntries, MATRIX_GROUPS, SHOP_STAGES, shopPoolForRank, type MatrixGroup } from './herbMatrixModel'
import { cultivationEfficiencyTitle, elementStyle, formatCultivationEfficiency, formatGridEfficiency, formatPrice, gridEfficiencyTitle, matrixAttributes, plantingTimeLabel } from './herbPresentation'

export function HerbMatrix({ herbs, group, selected, onSelect, loading }: {
  herbs: ZaohuaHerb[]; group: MatrixGroup; selected?: number; onSelect: (herb: ZaohuaHerb) => void; loading: boolean
}) {
  const groupInfo = MATRIX_GROUPS.find(item => item.value === group)
  const columns = matrixColumns(group)
  const prices = matrixPriceColumns(group, columns)
  const rows = buildMatrixRows(herbs)
  const shop = group === 'shop'
  const count = shop ? SHOP_STAGES.length : columns.length

  return <CatalogScroll label="药材归纳表" footer={loading && <p role="status" className="empty-state">正在读取归纳表…</p>}>
    <table className="herb-matrix" aria-label="药材归纳表">
      <thead>
        <tr>
          <th rowSpan={2} scope="col" className="sticky-grade-rank">品级</th>
          <th rowSpan={2} scope="col" className="sticky-grade-name">品阶</th>
          <th rowSpan={2} scope="col" className="planting-time-column">种植<br />时间</th>
          {prices.map(column => <th key={column.key} rowSpan={2} scope="col" className="matrix-price">{column.label}</th>)}
          <th colSpan={count} scope="colgroup">{shop ? '灵材铺 · 每30日刷新' : `${groupInfo?.code} · ${groupInfo?.label}`}</th>
        </tr>
        <tr>
          {shop ? SHOP_STAGES.map(stage => <th key={stage.key} scope="col">{stage.label}</th>)
            : columns.map((column, index) => <th key={column.key} scope="col">{groupInfo?.code}{index + 1} · {column.label}</th>)}
        </tr>
      </thead>
      <tbody>{rows.map(row => <tr key={row.rank}>
        <td className="sticky-grade-rank number-cell">{row.rank}</td>
        <td className="sticky-grade-name"><GradeMeter className="matrix-grade-meter" rank={row.rank} label={row.gradeName} /></td>
        <td className="planting-time-cell number-cell"><strong className={row.rank >= 13 ? 'not-configured' : undefined}>{plantingTimeLabel(row.rank)}</strong></td>
        {prices.map(column => {
          const entries = matrixPriceEntries(row, column)
          return <td key={column.key} className="matrix-price number-cell">{entries.length ? entries.map(entry =>
            <span key={entry.price} className="matrix-price-entry" title={entry.names.join('、')}>
              {formatPrice(entry.price)}{entries.length > 1 && <small>{entry.names.length === 1 ? entry.names[0] : `${entry.names.length}种`}</small>}
            </span>) : '—'}</td>
        })}
        {row.rank >= 13 ? <td colSpan={count} className="unimplemented-cell">药材未实装</td>
          : shop ? SHOP_STAGES.map(stage => {
            const pool = shopPoolForRank(stage, row.rank)
            if (!pool) return <td key={stage.key} className="shop-pool-cell empty">—</td>
            if (pool.startRank !== row.rank) return null
            return <td key={stage.key} rowSpan={pool.endRank - pool.startRank + 1} className="shop-pool-cell">
              <strong>{pool.perItem === 'one' ? '每种1株' : '单种随机'}</strong>
              <span>{pool.label} · 共抽{pool.drawCount}株</span>{pool.note && <small>{pool.note}</small>}
            </td>
          }) : columns.map(column => <td key={column.key} className="matrix-cell">
            {row.cells.get(column.key)?.map(herb => <button key={herb.item_id} type="button" aria-pressed={selected === herb.item_id}
              className={`matrix-herb${selected === herb.item_id ? ' selected' : ''}`} onClick={() => onSelect(herb)}>
              <span className="matrix-herb-heading"><b>{herb.name}</b></span>
              <small>{matrixAttributes(herb, column.key).map(attribute =>
                <i key={attribute.element} className={attribute.value < 0 ? 'negative' : undefined} style={elementStyle(attribute.element) as CSSProperties}>
                  {attribute.label}{Math.abs(attribute.value)}
                </i>)}</small>
              <span className="matrix-efficiency-line"><em title={cultivationEfficiencyTitle(herb)}>{formatCultivationEfficiency(herb)}</em>
                <i>/</i><em title={gridEfficiencyTitle(herb)}>{formatGridEfficiency(herb)}</em></span>
            </button>)}
          </td>)}
      </tr>)}</tbody>
    </table>
  </CatalogScroll>
}
