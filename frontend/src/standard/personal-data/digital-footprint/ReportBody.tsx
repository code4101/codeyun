import React, { type ReactNode } from 'react'
import type { AdapterStatus, Confidence, FootprintReport, Sensitivity } from '@/api/digitalFootprint'
import styles from './footprint.module.css'

const statusText: Record<AdapterStatus, string> = { todo: '待运行', running: '运行中', done: '已完成', skipped: '已跳过' }
const confidenceText: Record<Confidence, string> = { known: '已确认', derived: '推证', unknown: '待确认' }
const sensitivityText: Record<Sensitivity, string> = { low: '低', medium: '中', high: '高' }

function range(start: string, end: string) {
  return start || end ? `${start || '?'} ~ ${end || '?'}` : '时间未知'
}

function externalUrl(value: string | null | undefined) {
  try {
    const url = new URL(value ?? '')
    if (url.protocol === 'https:' || url.protocol === 'http:') return url.href
  } catch { /* Sources can be absent or recorded as plain text. */ }
  return undefined
}

function ReportTable({ label, columns, children }: { label: string; columns: string[]; children: ReactNode }) {
  return <div className={styles.scroll} role="region" aria-label={label} tabIndex={0}>
    <div className={styles.track}>
      <table className={styles.table} aria-label={label}>
        <thead><tr>{columns.map(column => <th scope="col" key={column}>{column}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  </div>
}

export function ReportBody({ report }: { report: FootprintReport }) {
  const { seedIdentifiers, timelineNodes, collectionAdapters, findings, derivedBirthYear } = report
  const summary = [
    { value: seedIdentifiers.length, label: '标识符入口' },
    { value: seedIdentifiers.filter(item => item.sensitivity !== 'low').length, label: '中高敏感标识符' },
    { value: timelineNodes.filter(item => item.confidence !== 'known').length, label: '需标注推证的时间线节点' },
    { value: `${collectionAdapters.filter(item => item.status === 'done').length} / ${collectionAdapters.length}`, label: '已完成的采集源' },
  ]

  return <>
    <dl className={styles.summary}>{summary.map(item => <div key={item.label}><dt>{item.label}</dt><dd>{item.value}</dd></div>)}</dl>

    <section className={styles.block} aria-labelledby="footprint-timeline">
      <h2 id="footprint-timeline">时间线倒推</h2>
      <p>以已知履历为锚点，按学制推算其余时间节点。</p>
      <ol className={styles.timeline}>{timelineNodes.map(node => <li key={node.id} data-confidence={node.confidence}>
        <span className={styles.dates}>{range(node.start, node.end)}</span>
        <div className={styles.node}>
          <div><strong>{node.stage}</strong> {node.org} <span className={styles.badge} data-kind={node.confidence}>{confidenceText[node.confidence]}</span></div>
          <p>{node.basis}</p>
        </div>
      </li>)}</ol>
      <p>推算出生年 <strong>{derivedBirthYear.from}–{derivedBirthYear.to}</strong>（{derivedBirthYear.basis}）</p>
    </section>

    <section className={styles.block} aria-labelledby="footprint-identifiers">
      <h2 id="footprint-identifiers">标识符入口</h2>
      <ReportTable label="标识符入口" columns={['维度', '值', '敏感度', '检索强度']}>
        {seedIdentifiers.map(seed => <tr key={seed.id}>
          <td>{seed.kind}</td><td>{seed.value}</td>
          <td><span className={styles.badge} data-kind={seed.sensitivity}>{sensitivityText[seed.sensitivity]}</span></td>
          <td>{seed.uniqueness === 'strong' ? '强标识' : '弱标识'}</td>
        </tr>)}
      </ReportTable>
    </section>

    <section className={styles.block} aria-labelledby="footprint-adapters">
      <h2 id="footprint-adapters">采集源</h2>
      <ReportTable label="采集源" columns={['采集源', '覆盖维度', '推荐工具', '状态', '说明']}>
        {collectionAdapters.map(adapter => <tr key={adapter.id}>
          <td>{adapter.name}</td><td>{adapter.dimension}</td><td>{adapter.tool}</td>
          <td><span className={styles.badge} data-kind={adapter.status}>{statusText[adapter.status]}</span></td><td>{adapter.note}</td>
        </tr>)}
      </ReportTable>
    </section>

    <section className={styles.block} aria-labelledby="footprint-findings">
      <h2 id="footprint-findings">发现</h2>
      {findings.length ? <ReportTable label="发现" columns={['字段', '值', '来源', '敏感度', '采集时间']}>
        {findings.map(finding => {
          const href = externalUrl(finding.sourceUrl)
          return <tr key={finding.id}><td>{finding.field}</td><td>{finding.value}</td>
            <td>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{finding.sourceUrl}</a> : finding.sourceUrl || '—'}</td>
            <td><span className={styles.badge} data-kind={finding.sensitivity}>{sensitivityText[finding.sensitivity]}</span></td>
            <td>{finding.collectedAt || '—'}</td>
          </tr>
        })}
      </ReportTable> : <p>暂无采集结果。</p>}
    </section>

    <section className={styles.block} aria-labelledby="footprint-boundary">
      <h2 id="footprint-boundary">使用边界</h2>
      <p>限本人自查、本人授权或自有资产评估。报告仅对获准访问此功能的账号开放。</p>
    </section>
  </>
}
