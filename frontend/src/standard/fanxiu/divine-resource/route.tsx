import React, { type ReactNode } from 'react'
import { baiyeOptions, DAILY_OUTPUT_STONE_VALUE, divineChestOptions, divineResources } from './divineResource'
import './divineResource.css'

interface ResourceTableProps {
  id: string
  title: string
  headers: readonly string[]
  numericColumns: readonly number[]
  summary?: ReactNode
  children: ReactNode
}

function ResourceTable({ id, title, headers, numericColumns, summary, children }: ResourceTableProps) {
  return <section className="divine-resource-card">
    <h2 id={id}>{title}</h2>
    <div className="divine-resource-card-body">
      {summary}
      <div className="divine-resource-table-scroll" role="region" aria-labelledby={id} tabIndex={0}>
        <table className="divine-resource-table" aria-labelledby={id}>
          <thead>
            <tr>
              <th className="divine-resource-index" scope="col">编号</th>
              {headers.map((header, index) => <th
                className={numericColumns.includes(index) ? 'divine-resource-number' : undefined}
                key={header}
                scope="col"
              >{header}</th>)}
            </tr>
          </thead>
          <tbody>{children}</tbody>
        </table>
      </div>
    </div>
  </section>
}

function formatStoneValue(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/\.?0+$/, '')
}

function ValueMultiplier({ value, percent, min, max }: { value: number; percent: number; min: number; max: number }) {
  const normalized = max > min ? (value - min) / (max - min) : 1
  const fill = `${(26 + normalized * 74).toFixed(1)}%`
  const active = `rgba(47, 109, 246, ${(0.16 + normalized * 0.4).toFixed(3)})`
  const rest = `rgba(47, 109, 246, ${(0.05 + normalized * 0.06).toFixed(3)})`
  return <span className="divine-resource-multiplier" style={{
    background: `linear-gradient(90deg, ${active} ${fill}, ${rest} ${fill})`,
    color: normalized > 0.55 ? '#123a94' : '#1d4ed8',
    fontWeight: normalized > 0.92 ? 700 : 600,
  }}>{percent}%</span>
}

function ResourceSummary() {
  return <dl className="divine-resource-summary">
    <div>
      <dt>统一日产值</dt>
      <dd>{DAILY_OUTPUT_STONE_VALUE} 灵石</dd>
    </div>
    <div>
      <dt>小绿瓶</dt>
      <dd>1 次 = 1 天自然产出</dd>
    </div>
  </dl>
}

export default function FanxiuDivineResource() {
  return <div className="divine-resource-page">
    <h1>活动列表 · 神物资源</h1>
    <ResourceTable
      id="divine-resource-base"
      title="神物基础折算"
      headers={['神物', '对应活动', '单件价值(灵石)', '日产数量', '周产数量']}
      numericColumns={[2, 3, 4]}
      summary={<ResourceSummary />}
    >
      {divineResources.map((row, index) => <tr key={row.name}>
        <td className="divine-resource-index">{index + 1}</td>
        <th scope="row">{row.name}</th>
        <td>{row.activity}</td>
        <td className="divine-resource-number">{row.unitStoneValue}</td>
        <td className="divine-resource-number">{row.dailyOutputCount}</td>
        <td className="divine-resource-number">{row.weeklyOutputCount}</td>
      </tr>)}
    </ResourceTable>

    <ResourceTable
      id="divine-resource-chest"
      title="月光神物宝匣"
      headers={['神物', '宝匣数量', '单件价值(灵石)', '总价值(灵石)', '倍率']}
      numericColumns={[1, 2, 3, 4]}
    >
      {divineChestOptions.rows.map((row, index) => <tr key={row.name}>
        <td className="divine-resource-index">{index + 1}</td>
        <th scope="row">{row.name}</th>
        <td className="divine-resource-number">{row.optionCount}</td>
        <td className="divine-resource-number">{row.unitStoneValue}</td>
        <td className="divine-resource-number">{formatStoneValue(row.totalStoneValue)}</td>
        <td className="divine-resource-number">
          <ValueMultiplier value={row.totalStoneValue} percent={row.relativeValuePercent} min={divineChestOptions.min} max={divineChestOptions.max} />
        </td>
      </tr>)}
    </ResourceTable>

    <ResourceTable
      id="divine-resource-baiye"
      title="拜谒日常"
      headers={['选项', '奖励内容', '总价值(灵石)', '倍率']}
      numericColumns={[2, 3]}
    >
      {baiyeOptions.rows.map((row, index) => <tr key={row.optionName}>
        <td className="divine-resource-index">{index + 1}</td>
        <th scope="row">{row.optionName}</th>
        <td>{row.rewardSummary}</td>
        <td className="divine-resource-number">{formatStoneValue(row.totalStoneValue)}</td>
        <td className="divine-resource-number">
          <ValueMultiplier value={row.totalStoneValue} percent={row.relativeValuePercent} min={baiyeOptions.min} max={baiyeOptions.max} />
        </td>
      </tr>)}
    </ResourceTable>
  </div>
}
