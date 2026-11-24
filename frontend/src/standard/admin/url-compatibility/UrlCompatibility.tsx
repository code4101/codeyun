import React, { useState } from 'react'
import type { UrlCompatibilityRule } from '@/router/urlCompatibility'
import styles from './urlCompatibility.module.css'

type SortOrder = 'none' | 'ascending' | 'descending'
const nextOrder: Record<SortOrder, SortOrder> = { none: 'ascending', ascending: 'descending', descending: 'none' }

export default function UrlCompatibility({ rules }: { rules: UrlCompatibilityRule[] }) {
  const [search, setSearch] = useState('')
  const [kind, setKind] = useState('')
  const [order, setOrder] = useState<SortOrder>('none')
  const kinds = [...new Set(rules.map(rule => rule.kind))]
  const text = search.trim().toLowerCase()
  const visible = rules.filter(rule => (!kind || rule.kind === kind)
    && `${rule.from} ${rule.to} ${rule.source}`.toLowerCase().includes(text))
  if (order !== 'none') {
    visible.sort((left, right) => order === 'ascending' ? left.from.localeCompare(right.from) : right.from.localeCompare(left.from))
  }

  return (
    <section className={styles.page}>
      <h1>旧 URL 兼容</h1>
      <p className={styles.description}>目标为下一跳，路径参数按实际地址替换。访问权限由目标页面控制。</p>
      <div className={styles.filters}>
        <input type="search" value={search} aria-label="搜索兼容地址" placeholder="搜索旧地址或目标地址"
          onChange={event => setSearch(event.target.value)} />
        <select aria-label="兼容方式" value={kind} onChange={event => setKind(event.target.value)}>
          <option value="">全部兼容方式</option>
          {kinds.map(value => <option key={value}>{value}</option>)}
        </select>
        <span role="status">{visible.length} / {rules.length} 条</span>
      </div>
      <table>
        <thead><tr>
          <th scope="col" aria-sort={order}>
            <button type="button" onClick={() => setOrder(nextOrder[order])}>旧 URL
              {' '}<span aria-hidden="true">{order === 'ascending' ? '↑' : order === 'descending' ? '↓' : '↕'}</span>
            </button>
          </th>
          <th scope="col">目标 URL（下一跳）</th>
          <th scope="col">兼容方式</th>
          <th scope="col">来源</th>
        </tr></thead>
        <tbody>
          {visible.map(rule => (
            <tr key={JSON.stringify([rule.from, rule.to, rule.kind, rule.source])}>
              <td>
                <details>
                  <summary><code>{rule.from}</code></summary>
                  <pre>{rule.detail}</pre>
                </details>
              </td>
              <td><code>{rule.to}</code></td>
              <td>{rule.kind}</td>
              <td>{rule.source}</td>
            </tr>
          ))}
          {!visible.length && <tr><td colSpan={4}>没有匹配的兼容规则</td></tr>}
        </tbody>
      </table>
    </section>
  )
}
