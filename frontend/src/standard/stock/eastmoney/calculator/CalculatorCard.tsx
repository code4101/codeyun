import React from 'react'
import type { EastmoneyCalculatorItem, EastmoneyTradeRecord } from '@/api/eastmoney'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { displayTime } from '../history/historyModel'
import { formatScaledPrice, multipliers, parsePrice, priceMarker, targetKey, type Quote } from './calculatorModel'

export function CalculatorCard({ item, trades, rate, quote, loadingTrades, change, remove }: {
  item: EastmoneyCalculatorItem
  trades: EastmoneyTradeRecord[]
  rate?: number | null
  quote?: Quote
  loadingTrades: boolean
  change: (value: string) => void
  remove: () => void
}) {
  const base = parsePrice(item.base_price)
  const marker = base ? priceMarker(item, quote, rate) : null
  return <section className="calculator-row" aria-label={item.name}>
    <div className="calculator-label">
      <strong>{item.name}</strong><span>{targetKey(item)}</span>
      {!base && <span className="input-error">价格格式不正确</span>}
    </div>
    <CatalogViewport label={`${item.name}价格轴`} className="axis-scroll">
      <div className={base ? 'price-axis' : 'price-axis has-error'}>
        {multipliers.map(multiplier => <div key={multiplier}
          className={`axis-point ${multiplier === 100 ? 'is-base' : multiplier < 100 ? 'is-lower' : 'is-higher'}`}>
          <div className="point-value">{multiplier === 100
            ? <input value={item.base_price} aria-label={`${item.name}的基数价格`} aria-invalid={!base}
              inputMode="decimal" placeholder="26.200" spellCheck={false} onChange={event => change(event.currentTarget.value)} />
            : <strong>{formatScaledPrice(base, multiplier)}</strong>}</div>
          <span className="point-marker" aria-hidden="true" /><span className="point-label">{multiplier}%</span>
        </div>)}
        {marker && <div className={`current-price-marker${marker.boundary ? ` is-${marker.boundary}-boundary` : ''}`}
          style={{ left: marker.left }} title={marker.title}>
          <span className="current-price-pointer" aria-hidden="true" />
          <span className="current-price-label">现价{marker.price}
            {marker.feeGap && <small className="fee-gap">手续费{marker.feeGap}</small>}
          </span>
        </div>}
      </div>
    </CatalogViewport>
    <div className="trade-history">
      <div className="trade-history-head"><span>最近交易</span></div>
      <CatalogViewport label={`${item.name}最近交易`} className="trade-table-scroll">
        <table className="trade-table">
          <thead><tr><th scope="col">时间</th><th scope="col">价格</th><th scope="col">交易数量（+买入 / −卖出）</th></tr></thead>
          <tbody>
            {!trades.length && <tr><td className="empty-trades" colSpan={3}>{loadingTrades ? '正在读取历史成交' : '暂无历史成交'}</td></tr>}
            {trades.slice(0, 10).map(trade => {
              const sell = trade.direction.includes('卖')
              const quantity = trade.quantity.trim().replace(/^[+-]/, '')
              return <tr key={trade.id}>
                <td className="trade-time">{displayTime(trade)}</td>
                <td className="trade-price">{trade.price || '—'}</td>
                <td className={`trade-quantity${sell ? ' is-sell' : trade.direction.includes('买') ? ' is-buy' : ''}`}>
                  {quantity ? `${sell ? '-' : ''}${quantity}` : '—'}
                </td>
              </tr>
            })}
          </tbody>
        </table>
      </CatalogViewport>
    </div>
    <button className="remove-button" type="button" aria-label={`删除${item.name}`} onClick={remove}>−</button>
  </section>
}
