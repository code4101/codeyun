import React, { useEffect, useState, type CSSProperties } from 'react'
import { fetchAttendanceOrderRefundHistory, type AttendanceOrderRefundHistoryItem, type AttendanceOrderRefundHistoryPage } from '@/api/attendance'
import { errorMessage } from '@/api/httpErrors'
import { StandardPagination } from '@/components/StandardPagination'
import { markBootPerf, markBootPerfAsync } from '@/utils/bootPerf'
import { formatNoteDateTimeDetailed } from '@/utils/dateFormat'
import { formatMoney } from './orderDrafts'

export interface HistoryQuery { page: number; pageSize: number; revision: number }

const pageSizes = [20, 50, 100]
const labels = ['操作时间', '操作人', '学员名称', '微信支付订单号', '商户订单号', '订单金额', '已返款', '剩余金额', '退款额度', '退款原因', '处理结果']
const foreground = (color?: string | null): CSSProperties | undefined => color ? { color } : undefined

export function RefundHistory({ active, signal, query, changeQuery }: {
  active: boolean
  signal: AbortSignal
  query: HistoryQuery
  changeQuery: React.Dispatch<React.SetStateAction<HistoryQuery>>
}) {
  const [result, setResult] = useState<AttendanceOrderRefundHistoryPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    if (!active || signal.aborted) return
    const request = new AbortController()
    const requestSignal = AbortSignal.any([signal, request.signal])
    setLoading(true)
    setError('')
    void markBootPerfAsync('attendance-orders.refund-history.fetch', () => fetchAttendanceOrderRefundHistory({
      page: query.page, page_size: query.pageSize,
    }, requestSignal)).then(data => {
      if (requestSignal.aborted) return
      setResult(data)
      markBootPerf('attendance-orders.refund-history.data-ready', { items: data.items.length })
    }, reason => {
      if (!requestSignal.aborted) setError(errorMessage(reason) || '加载退款历史失败')
    }).finally(() => {
      if (!requestSignal.aborted) setLoading(false)
    })
    return () => request.abort()
  }, [active, query, signal])

  return <section className="order-panel" aria-label="退款历史" aria-busy={loading}>
    <header className="order-panel-header">
      <h2>退款历史</h2>
      {loading && <span className="order-status" role="status">{result ? '刷新中…' : '加载中…'}</span>}
    </header>
    {error && <p className="order-error" role="alert">{error} <button type="button" onClick={() => changeQuery(value => ({ ...value, revision: value.revision + 1 }))}>重试</button></p>}
    {result && <>
      <div className="order-table-scroll order-history-table">
        <table className="order-table" aria-label="退款历史">
          <thead><tr>{labels.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{result.items.map(row => <tr key={row.id}>
            <td style={foreground(row.foreground_colors?.created_day)}>{formatNoteDateTimeDetailed(row.created_at)}</td>
            <td style={foreground(row.foreground_colors?.operator)}>{row.operator_name || '-'}</td>
            <td>{row.student_name || '-'}</td>
            <td className="order-code">{row.wechat_order_id || '-'}</td>
            <td className="order-code">{row.merchant_order_id || '-'}</td>
            <td>{row.order_amount || '-'}</td><td>{row.refunded_amount || '-'}</td>
            <td>{row.remaining_amount || '-'}</td><td>{row.refund_amount || '-'}</td>
            <td className="order-wrap" title={row.refund_reason || '-'}>{row.refund_reason || '-'}</td>
            <td className="order-wrap" title={row.result_text || '-'}>{row.result_text || '-'}</td>
          </tr>)}{!result.items.length && <tr><td className="order-empty" colSpan={labels.length}>暂无退款历史</td></tr>}</tbody>
        </table>
      </div>
      <div className="order-mobile-records">
        {result.items.map(row => <HistoryCard key={row.id} row={row} />)}
        {!result.items.length && <p className="order-empty">暂无退款历史</p>}
      </div>
      {result.total > 0 && <div className="order-pagination"><StandardPagination
        page={result.page} pageSize={result.page_size} total={result.total} pageSizeOptions={pageSizes} disabled={loading}
        onPageChange={page => changeQuery(value => ({ ...value, page }))}
        onPageSizeChange={pageSize => changeQuery(value => ({ ...value, page: 1, pageSize }))}
      /></div>}
    </>}
  </section>
}

function HistoryCard({ row }: { row: AttendanceOrderRefundHistoryItem }) {
  return <article className="order-mobile-card">
    <header><strong>{row.student_name || '-'}</strong><strong>{formatMoney(row.refund_amount)}</strong></header>
    <span style={foreground(row.foreground_colors?.created_day)}>{formatNoteDateTimeDetailed(row.created_at)}</span>
    <dl>
      <div><dt>操作人</dt><dd style={foreground(row.foreground_colors?.operator)}>{row.operator_name || '-'}</dd></div>
      <div><dt>订单号</dt><dd>{row.wechat_order_id || row.merchant_order_id || '-'}</dd></div>
      <div><dt>退款原因</dt><dd>{row.refund_reason || '-'}</dd></div>
      <div><dt>处理结果</dt><dd>{row.result_text || '-'}</dd></div>
    </dl>
  </article>
}
