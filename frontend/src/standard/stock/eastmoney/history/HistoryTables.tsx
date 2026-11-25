import React from 'react'
import type { EastmoneyTradeRecord } from '@/api/eastmoney'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import {
  amountCurrency, displayFeeRate, displayNumber, displaySummaryFeeRate, displayText, displayTime, marketText, regulationFee,
  type SecuritySummaryRow, type SummarySort, type SummarySortKey,
} from './historyModel'

function Security({ name, code }: { name: string; code: string }) {
  return <div className="trade-security"><strong>{displayText(name)}</strong><small>{displayText(code)}</small></div>
}

export function TradesTable({ rows, openFilter, filter }: { rows: EastmoneyTradeRecord[]; openFilter: () => void; filter: string }) {
  return <CatalogViewport label="成交明细表格" className="trade-history-viewport">
    <table className="trade-history-table" aria-label="成交明细">
      <thead><tr>
        <th scope="col" aria-sort="descending">成交时间 ↓</th>
        <th scope="col">市场</th>
        <th scope="col"><button type="button" className="trade-filter" onClick={openFilter}>
          筛选证券{filter ? ` · ${filter}` : ''}
        </button></th>
        <th scope="col">方向</th>
        <th scope="col" className="trade-num">数量</th><th scope="col" className="trade-num">成交价</th>
        <th scope="col" className="trade-num">成交金额（原币）</th><th scope="col" className="trade-num">总费用</th>
        <th scope="col" className="trade-num" title="总费用 ÷ 人民币成交金额，港股逐笔按结算汇率折算">手续费率</th>
        <th scope="col" className="trade-num">佣金</th><th scope="col" className="trade-num">规费</th>
        <th scope="col" className="trade-num">印花税</th><th scope="col" className="trade-num">过户费</th>
        <th scope="col">成交编号</th>
      </tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        <td>{displayTime(row)}</td>
        <td><span className="trade-tag" title={row.market === 'HK' ? '成交额为港币，费用为人民币' : displayText(row.currency)}>
          {marketText(row.market)}
        </span></td>
        <td><Security code={row.security_code} name={row.security_name} /></td>
        <td><span className="trade-tag" data-direction={row.direction.includes('买') ? 'buy' : row.direction.includes('卖') ? 'sell' : undefined}>
          {displayText(row.direction)}
        </span></td>
        <td className="trade-num">{displayNumber(row.quantity_value, row.quantity)}</td>
        <td className="trade-num">{displayNumber(row.price_value, row.price)}</td>
        <td className="trade-num">{displayNumber(row.amount_value, row.amount)} {amountCurrency(row)}</td>
        <td className="trade-num trade-fee">{displayNumber(row.fee_value, row.fee)}</td>
        <td className="trade-num">{displayFeeRate(row)}</td>
        <td className="trade-num">{displayNumber(row.commission_value, row.commission)}</td>
        <td className="trade-num">{regulationFee(row)}</td>
        <td className="trade-num">{displayNumber(row.stamp_tax_value, row.stamp_tax)}</td>
        <td className="trade-num">{displayNumber(row.transfer_fee_value, row.transfer_fee)}</td>
        <td>{displayText(row.deal_id)}</td>
      </tr>)}</tbody>
    </table>
  </CatalogViewport>
}

const summaryColumns: { key: SummarySortKey; title: string; numeric?: boolean; tip?: string }[] = [
  { key: 'security', title: '证券' }, { key: 'market', title: '市场' },
  { key: 'buyAmount', title: '买入总额（原币）', numeric: true, tip: '不同币种按人民币等值排序' },
  { key: 'sellAmount', title: '卖出总额（原币）', numeric: true, tip: '不同币种按人民币等值排序' },
  { key: 'totalFee', title: '总手续费（人民币）', numeric: true },
  { key: 'feeRate', title: '来回手续费率', numeric: true, tip: '总手续费 ÷ 买卖平均成交额，港股逐笔按结算汇率折算' },
]

export function SummaryTable({ rows, sort, changeSort }: {
  rows: SecuritySummaryRow[]; sort: SummarySort; changeSort: (key: SummarySortKey) => void
}) {
  return <CatalogViewport label="证券汇总表格" className="trade-history-viewport">
    <table className="trade-history-table" aria-label="证券汇总">
      <thead><tr>{summaryColumns.map(column => <th key={column.key} scope="col"
        className={column.numeric ? 'trade-num' : undefined} aria-sort={sort.key === column.key ? sort.direction : undefined}
        title={column.tip}>
        <button type="button" onClick={() => changeSort(column.key)}>{column.title}
          {sort.key === column.key && <span aria-hidden="true">{sort.direction === 'ascending' ? ' ↑' : ' ↓'}</span>}
        </button>
      </th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.key}>
        <td><Security name={row.securityName} code={row.securityCode} /></td>
        <td><span className="trade-tag">{marketText(row.market)}</span></td>
        <td className="trade-num">{displayNumber(row.buyAmount)} {row.currency}</td>
        <td className="trade-num">{displayNumber(row.sellAmount)} {row.currency}</td>
        <td className="trade-num trade-fee">{displayNumber(row.totalFee)}</td>
        <td className="trade-num">{displaySummaryFeeRate(row)}</td>
      </tr>)}</tbody>
    </table>
  </CatalogViewport>
}
