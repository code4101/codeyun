import React, { useEffect, useMemo, useState, type CSSProperties } from 'react'
import { fetchAccountUsage, type AccountUsage as Usage, type UsageCategory } from '@/api/accountData'
import { formatChineseCompactNumber } from '@/utils/numberFormat'

const colors: Record<string, string> = { notes: '#5684e8', sheets: '#3da997', library: '#bd8a48', project_graph: '#8d70cf' }
const sizeFormat = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 4 })

function bytes(value: number) {
  if (value === 0) return '0 B'
  const unit = Math.min(Math.floor(Math.log(value) / Math.log(1024)), 4)
  return `${sizeFormat.format(value / 1024 ** unit)} ${['B', 'KiB', 'MiB', 'GiB', 'TiB'][unit]}`
}

function count(value?: number) {
  return value === undefined ? '—' : formatChineseCompactNumber(value)
}

function breakdown(item: UsageCategory) {
  const parts: { label: string; count?: number; bytes: number; retained_bytes?: number }[] = [...item.parts]
  if (item.key === 'library') parts.push({ label: '服务器文件与书籍资源', bytes: item.file_bytes })
  return parts.sort((a, b) => b.bytes - a.bytes)
}

function Share({ bytes: size, total }: { bytes: number; total: number }) {
  const percentage = total ? size / total * 100 : 0
  return <td className="share-cell"><span className="share-fill" style={{ width: `${percentage}%` }} aria-hidden="true" />
    <span>{Math.round(percentage)}%</span></td>
}

export function AccountUsage() {
  const [usage, setUsage] = useState<Usage | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, reload] = useState(0)
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const categories = useMemo(() => [...(usage?.categories ?? [])].sort((a, b) => b.total_bytes - a.total_bytes), [usage])
  useEffect(() => {
    const current = new AbortController()
    void fetchAccountUsage(current.signal).then(result => {
      if (!current.signal.aborted) setUsage(result)
    }, () => {
      if (!current.signal.aborted) setFailed(true)
    })
    return () => current.abort()
  }, [attempt])

  function setAllExpanded(open: boolean) {
    setExpanded(Object.fromEntries(categories.map(item => [item.key, open])))
  }

  return <section aria-labelledby="account-usage-heading" aria-busy={!failed && !usage}>
    <div className="storage-toolbar">
      <h2 id="account-usage-heading" className="section-title">存储用量</h2>
      {usage && <><span className="updated-at">更新于 {new Date(usage.generated_at * 1000).toLocaleString()}</span>
        <button type="button" onClick={() => setAllExpanded(true)}>全部展开</button>
        <button type="button" onClick={() => setAllExpanded(false)}>全部收起</button></>}
    </div>
    {failed ? <p className="usage-warning" role="alert">统计加载失败。 <button type="button" onClick={() => { setFailed(false); reload(value => value + 1) }}>重试</button></p>
      : !usage && <p role="status" className="loading">正在统计资源与存储空间…</p>}
    {usage && <>
      {categories.some(item => item.unavailable_count > 0) && <p className="usage-warning" role="status">部分目录无法读取或包含链接，当前显示已统计部分。</p>}
      <div className="usage-table-scroll" tabIndex={0} role="region" aria-label="存储用量明细">
        <table className="usage-table" aria-label="账号存储用量，按占用空间降序排列">
          <colgroup><col className="name-col" /><col className="size-col" /><col className="share-col" /><col className="count-col" /><col className="retained-col" /></colgroup>
          <thead><tr><th scope="col">名称</th><th scope="col" aria-sort="descending">占用空间 ↓</th><th scope="col">占总量</th><th scope="col">数量</th><th scope="col">其中回收站</th></tr></thead>
          <tbody><tr className="total-row"><th scope="row">已统计合计</th><td>{bytes(usage.total_bytes)}</td><td>{usage.total_bytes ? '100%' : '—'}</td>
            <td>{count(categories.reduce((sum, item) => sum + item.resource_count, 0))}</td><td>{bytes(categories.reduce((sum, item) => sum + item.retained_bytes, 0))}</td></tr></tbody>
          {categories.map(item => {
            const open = Boolean(expanded[item.key])
            const toggle = () => setExpanded(previous => ({ ...previous, [item.key]: !previous[item.key] }))
            return <tbody key={item.key} style={{ '--category-color': colors[item.key] } as CSSProperties}>
              <tr className="category-row" onClick={toggle}>
                <th scope="row"><button type="button" className="tree-toggle" aria-expanded={open} aria-label={`${open ? '收起' : '展开'}${item.title}`}
                  onClick={event => { event.stopPropagation(); toggle() }}><span className={`chevron${open ? ' open' : ''}`} aria-hidden="true">›</span>
                  <span className="category-dot" aria-hidden="true" />{item.title}</button></th>
                <td>{bytes(item.total_bytes)}</td><Share bytes={item.total_bytes} total={usage.total_bytes} />
                <td>{count(item.resource_count)}</td><td>{item.retained_bytes ? bytes(item.retained_bytes) : '—'}</td>
              </tr>
              {open && breakdown(item).map(part => <tr key={part.label} className="detail-row">
                <th scope="row"><span className="tree-leaf">{part.label}</span></th><td>{bytes(part.bytes)}</td>
                <Share bytes={part.bytes} total={usage.total_bytes} /><td>{count(part.count)}</td><td>{part.retained_bytes ? bytes(part.retained_bytes) : '—'}</td>
              </tr>)}
              {open && Boolean(item.external_reference_bytes || item.unknown_external_size_count) && <tr className="external-row"><td colSpan={5}>
                外部 PDF 引用 {bytes(item.external_reference_bytes)}，不计入占用{item.unknown_external_size_count > 0 && `，${item.unknown_external_size_count} 份大小未知`}
              </td></tr>}
            </tbody>
          })}
        </table>
      </div>
      <p className="ownership-note">共享资源只计入拥有者账号。展开分类查看明细，数量按各行对应的资源或记录统计。</p>
      <details className="accounting-notes"><summary>统计口径</summary><ul>{usage.notes.map(note => <li key={note}>{note}</li>)}</ul></details>
    </>}
  </section>
}
