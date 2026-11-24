import React, { useMemo, useState } from 'react'
import type { ZaohuaHerb, ZaohuaHerbMeta, ZaohuaPastureBuilding, ZaohuaPastureSolution, ZaohuaPastureSolutionCell } from '@/api/zaohua'
import { CatalogScroll } from '../components/CatalogScroll'
import type { PlantingPlan } from './pastureStrategy'
import { boundedInteger, type StrategyRow } from './pastureState'

const coefficient = (cell: ZaohuaPastureSolutionCell) => Math.max(1, Number(cell.coefficient) || 1)

function plotStyle(cell: ZaohuaPastureSolutionCell, depthLimit: number, herb?: ZaohuaHerb) {
  if (cell.kind !== 'plot' && !cell.productive) return {}
  const hue = cell.productive ? 198 : herb ? (Math.imul(herb.item_id, 2654435761) >>> 0) % 360 : 105
  const depth = depthLimit > 1 ? (coefficient(cell) - 1) / (depthLimit - 1) : 0
  const saturation = cell.productive ? 44 : herb ? 48 : 34
  const lightness = 96 - depth * 14
  return {
    backgroundColor: `hsl(${hue} ${saturation}% ${lightness}%)`,
    borderColor: `hsl(${hue} ${Math.min(68, saturation + 10)}% ${Math.max(48, lightness - 24)}%)`,
  }
}

export function PastureBoard({ solution, buildings, herbs, plan }: {
  solution: ZaohuaPastureSolution; buildings: ZaohuaPastureBuilding[]; herbs: ZaohuaHerb[]; plan: PlantingPlan | null
}) {
  const buildingsById = useMemo(() => new Map(buildings.map(building => [building.build_id, building])), [buildings])
  const herbsById = useMemo(() => new Map(herbs.map(herb => [herb.item_id, herb])), [herbs])
  const { cells } = solution
  if (!cells.length) return null
  const xs = cells.map(cell => cell.x), ys = cells.map(cell => cell.y)
  const minX = Math.min(...xs), minY = Math.min(...ys)
  const maxCoefficient = Math.max(1, ...cells.filter(cell => cell.kind === 'plot' || cell.productive).map(coefficient))

  return <CatalogScroll label="洞天布局">
    <div className="board" role="grid" aria-label="洞天格子" style={{
      gridTemplateColumns: `repeat(${Math.max(...xs) - minX + 1}, var(--zaohua-plot-size))`,
      gridTemplateRows: `repeat(${Math.max(...ys) - minY + 1}, var(--zaohua-plot-size))`,
    }}>
      {cells.map(cell => {
        const herb = herbsById.get(plan?.herbByCell.get(cell.index) ?? 0)
        const building = buildingsById.get(cell.building_id ?? 0)
        return <div key={cell.index} role="gridcell" className={`plot-cell${cell.kind === 'building' ? ' building' : ''}`}
          style={{ gridColumn: cell.x - minX + 1, gridRow: cell.y - minY + 1, ...plotStyle(cell, maxCoefficient, herb) }}>
          {cell.kind === 'plot' ? <>
            {herb?.icon_url && <img className="crop-icon" src={herb.icon_url} alt="" />}
            <div className="plot-title"><span className="plot-name">{herb?.name ?? '灵田'}</span><small>×{coefficient(cell)}</small></div>
            {!plan && !!(cell.speed_count || cell.yield_count) && <small className="factor-detail">
              泉×{1 + (cell.speed_count || 0)} · 枢×{1 + (cell.yield_count || 0)}
            </small>}
          </> : <>
            {!cell.productive && building?.image_url && <img src={building.image_url} alt="" />}
            {cell.productive ? <div className="plot-title"><span>{building?.name}</span><small>×{coefficient(cell)}</small></div>
              : <span>{cell.building_id === -1 ? '特殊格' : building?.name}</span>}
          </>}
        </div>
      })}
    </div>
  </CatalogScroll>
}

export function StrategyEditor({ meta, herbs, rows, plan, pending, error, change }: {
  meta: ZaohuaHerbMeta | null; herbs: ZaohuaHerb[]; rows: StrategyRow[]; plan: PlantingPlan | null
  pending: boolean; error: string; change: (rows: StrategyRow[]) => void
}) {
  const update = (index: number, row: StrategyRow) => change(rows.map((previous, position) => position === index ? row : previous))
  return <section className="strategy-panel" aria-labelledby="strategy-title">
    <div className="strategy-title" id="strategy-title">
      <span>种植策略</span><button type="button" aria-label="添加种植策略" onClick={() => change([...rows, { grade: meta?.grades[0]?.name ?? '', herbId: '', demand: 1 }])}>+</button>
      {plan && <strong>每生产 1 份约需 {plan.daysPerUnit.toFixed(2)} 天</strong>}
      {pending && <small role="status">正在计算种植分配…</small>}
    </div>
    {!!rows.length && <CatalogScroll label="种植策略明细">
      <div className="strategy-table">
        <div className="strategy-columns" aria-hidden="true"><span>品级</span><span>药材</span><span>需求数量</span><span>产出比例</span></div>
        {rows.map((row, index) => <div key={index} className="strategy-row">
          <select value={row.grade} aria-label={`第${index + 1}行品级`} onChange={event => update(index, { ...row, grade: event.target.value, herbId: '' })}>
            <option value="">选择品级</option>{meta?.grades.map(grade => <option key={grade.grade_id}>{grade.name}</option>)}
          </select>
          <HerbPicker key={row.grade} value={row.herbId} grade={row.grade} herbs={herbs} index={index}
            change={herbId => update(index, { ...row, herbId })} />
          <input type="number" min={1} max={999} value={row.demand} aria-label={`第${index + 1}行需求数量`}
            onChange={event => update(index, { ...row, demand: boundedInteger(event.target.value, 1, 999, 1) })} />
          <input readOnly value={plan?.ratios.get(index)?.toFixed(2) ?? ''} className="ratio-input" aria-label={`第${index + 1}行相对产出比例`} />
          <button type="button" className="remove-row" aria-label={`删除第${index + 1}行`} onClick={() => change(rows.filter((_, position) => position !== index))}>−</button>
        </div>)}
      </div>
    </CatalogScroll>}
    {error ? <p className="pasture-error" role="alert">{error}</p>
      : !!rows.length && !plan && !pending && <small className="strategy-hint">选择药材后，会在布局中标注对应的种植位置。</small>}
  </section>
}

function HerbPicker({ grade, value, herbs, index, change }: {
  grade: string; value: number | ''; herbs: ZaohuaHerb[]; index: number; change: (id: number | '') => void
}) {
  const [query, setQuery] = useState('')
  const options = herbs.filter(item => item.grade_name === grade && (item.item_id === value || item.name.includes(query.trim())))
  return <div className="herb-picker">
    <input type="search" aria-label={`搜索第${index + 1}行药材`} placeholder="搜索药材" value={query} onChange={event => setQuery(event.target.value)} />
    <select value={value} aria-label={`第${index + 1}行药材`} onChange={event => change(Number(event.target.value) || '')}>
      <option value="">选择药材</option>{options.map(item => <option key={item.item_id} value={item.item_id}>{item.name}</option>)}
    </select>
  </div>
}
