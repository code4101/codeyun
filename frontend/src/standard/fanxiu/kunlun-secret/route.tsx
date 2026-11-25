import React, { type ReactNode } from 'react'
import {
  costRows, exchangeRows, formatGiftRate, formatSpeed,
  maxBonusKeyCount, maxGiftRate, minGiftRate, rewardRows,
} from './kunlunSecret'
import './kunlunSecret.css'

interface KunlunCardProps {
  id: string
  title: string
  note?: string
  children: ReactNode
}

function KunlunCard({ id, title, note, children }: KunlunCardProps) {
  return <section className="kunlun-card">
    <header className="kunlun-card-header">
      <h2 id={id}>{title}</h2>
      {note && <span className="kunlun-card-note">{note}</span>}
    </header>
    <div className="kunlun-card-body">{children}</div>
  </section>
}

interface KunlunTableProps {
  headingId: string
  columns: readonly string[]
  className: string
  children: ReactNode
}

function KunlunTable({ headingId, columns, className, children }: KunlunTableProps) {
  return <div className="kunlun-table-scroll" role="region" aria-labelledby={headingId} tabIndex={0}>
    <table className={`kunlun-table ${className}`} aria-labelledby={headingId}>
      <thead>
        <tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  </div>
}

const costRowClass = { 任务: 'kunlun-cost-task', 灵石: 'kunlun-cost-stone', 代币: 'kunlun-cost-token' }

function GiftRate({ rate }: { rate: number }) {
  const hasSpread = maxGiftRate > minGiftRate
  const normalized = hasSpread ? (rate - minGiftRate) / (maxGiftRate - minGiftRate) : 1
  const fill = `${Math.max((rate / maxGiftRate) * 100, 24).toFixed(1)}%`
  const active = `rgba(47, 109, 246, ${(0.12 + normalized * 0.48).toFixed(3)})`
  const rest = `rgba(47, 109, 246, ${(0.03 + normalized * 0.08).toFixed(3)})`
  const isPeak = hasSpread && Math.abs(rate - maxGiftRate) < 1e-9
  return <span className={`kunlun-rate-pill${isPeak ? ' is-peak' : ''}`} style={{
    background: `linear-gradient(90deg, ${active} ${fill}, ${rest} ${fill})`,
    color: normalized > 0.55 ? '#123a94' : '#1d4ed8',
    fontWeight: normalized > 0.92 ? 700 : 600,
  }}>{formatGiftRate(rate)}</span>
}

export default function FanxiuKunlunSecret() {
  return <div className="kunlun-page">
    <h1>活动列表 · 昆仑秘藏</h1>

    <KunlunCard id="kunlun-strategy" title="攻略">
      <ol className="kunlun-strategy-list">
        <li>累计有20抽的时候可以准备抽，尝试抽1个奖。</li>
        <li>如果&lt;=15抽中，直接停止。</li>
        <li>&gt;=16抽中，则可以拉满到20抽，能再拿4抽不亏，领到的4抽不用。</li>
        <li>再倒霉20抽以上才中，可以同理依次类推考虑是否拉到40抽。</li>
      </ol>
    </KunlunCard>

    <KunlunCard id="kunlun-cost" title="购钥成本表">
      <KunlunTable
        headingId="kunlun-cost"
        columns={['类型', '价格', '购买密钥', '单价', '总计密钥', '总计代币', '速度']}
        className="kunlun-cost-table"
      >
        {costRows.map(row => <tr className={costRowClass[row.type]} key={row.totalKeys}>
          <td>{row.type}</td>
          <td>{row.price}</td>
          <td>{row.boughtKeys}</td>
          <td>{row.unitPriceText}</td>
          <td>{row.totalKeys}</td>
          <td>{row.totalTokens}</td>
          <td>{formatSpeed(row.totalKeys)}</td>
        </tr>)}
      </KunlunTable>
    </KunlunCard>

    <KunlunCard id="kunlun-reward" title="累抽赠送表">
      <KunlunTable
        headingId="kunlun-reward"
        columns={['累抽密钥', '额外赠送密钥', '累计赠送密钥', '赠送率']}
        className="kunlun-reward-table"
      >
        {rewardRows.map(row => <tr key={row.drawCount}>
          <th scope="row">{row.drawCount}</th>
          <td>
            <span className={`kunlun-bonus-pill${row.bonusKeyCount === maxBonusKeyCount ? ' is-peak' : ''}`}>
              +{row.bonusKeyCount}
            </span>
          </td>
          <td>{row.totalBonusKeyCount}</td>
          <td><GiftRate rate={row.giftRate} /></td>
        </tr>)}
      </KunlunTable>
    </KunlunCard>

    <KunlunCard id="kunlun-exchange" title="兑换宝阁" note="每抽可得 5 个昆仑古玉">
      <KunlunTable headingId="kunlun-exchange" columns={['名称', '昆仑古玉', '限购']} className="kunlun-exchange-table">
        {exchangeRows.map(row => <tr key={row.name}>
          <th scope="row">{row.name}</th>
          <td>{row.jadeCost}</td>
          <td>{row.purchaseLimit}</td>
        </tr>)}
      </KunlunTable>
    </KunlunCard>
  </div>
}
