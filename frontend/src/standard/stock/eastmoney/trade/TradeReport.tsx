import React, { useMemo } from 'react'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import type { EastmoneyTradeReport, EastmoneyTradeWorkbench } from '@/api/eastmoney'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { accountText, orderedHoldings } from './tradeModel'

export function TradeReport({ report, workbench, reportState, workbenchState }: {
  report?: EastmoneyTradeReport | null; workbench?: EastmoneyTradeWorkbench | null
  reportState: { loading: boolean; error: string; retry: () => void }
  workbenchState: { loading: boolean; error: string; retry: () => void }
}) {
  const html = useMemo(() => {
    const markdown = report?.markdown?.trim()
    if (!markdown) return ''
    const rendered = marked.parse(markdown, { async: false, breaks: true, gfm: true })
    const body = new DOMParser().parseFromString(DOMPurify.sanitize(rendered), 'text/html').body
    const first = body.querySelector('h1')
    if (first?.textContent?.trim() === '股票操作报告') first.remove()
    return body.innerHTML
  }, [report?.markdown])
  const holdings = orderedHoldings(workbench)
  return <section className="trade-report-section">
    <div className="trade-report-main">
      <header className="trade-actions">
        <h2>股票操作报告</h2>
        {report?.updated_at ? <small>更新于 {new Date(report.updated_at * 1000).toLocaleString('zh-CN', { hour12: false })}</small> : null}
      </header>
      {reportState.loading && <p role="status">正在读取报告</p>}
      {reportState.error && <p role="alert">{reportState.error}{' '}<button type="button" onClick={reportState.retry}>重试</button></p>}
      {html ? <article className="trade-report-markdown" dangerouslySetInnerHTML={{ __html: html }} />
        : !reportState.loading && !reportState.error && <p>暂无 AI 撰写的报告。</p>}
    </div>
    <aside className="trade-report-side">
      <h2>账户约束</h2>
      {workbenchState.loading ? <p role="status">正在读取账户约束</p> : <p>{accountText(workbench)}</p>}
      {workbenchState.error && <p role="alert">{workbenchState.error}{' '}<button type="button" onClick={workbenchState.retry}>重试</button></p>}
      {holdings.length ? <CatalogViewport label="持仓建议" className="trade-holdings-scroll">
        <table aria-label="持仓建议">
          <thead><tr><th scope="col">持仓</th><th scope="col">建议</th><th scope="col">数量/价格</th></tr></thead>
          <tbody>{holdings.map(row => <tr key={`${row.market}.${row.symbol}`}>
            <td>{row.name || `${row.market}.${row.symbol}`}</td><td>{row.action_text}</td>
            <td>{row.position?.quantity_text || '—'} · {row.operation?.price_text || '—'}</td>
          </tr>)}</tbody>
        </table>
      </CatalogViewport> : !workbenchState.loading && !workbenchState.error && <p>等待账户持仓数据。</p>}
    </aside>
  </section>
}
