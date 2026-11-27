import React, { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { StandardPagination } from '@/components/StandardPagination'
import type { NoteNode } from '@/api/noteRepository'
import { NoteCreateMenu } from '@/features/notes/components/NoteCreateMenu'
import styles from './listNotes.module.css'

const pageSizeOptions = [20, 50, 100, 200]
const columns = [
  { key: 'title', label: '标题' },
  { key: 'primary_category', label: '分类', width: 100 },
  { key: 'note_form', label: '形态', width: 88 },
  { key: 'completion_progress_expr', label: '进度', width: 100 },
  { key: 'weight', label: '权重', width: 80 },
  { key: 'private_level', label: '私密', width: 88 },
  { key: 'start_at', label: '起始时间', width: 176 },
] as const

type Sort = { key: typeof columns[number]['key']; direction: 'ascending' | 'descending' }

export interface NoteListRow extends NoteNode {
  key: string
  displayColor: string
  categoryLabel: string
  noteFormLabel: string
  progressLabel: string
  startAtBadgeStyle: CSSProperties
  formattedStartAt: string
}

interface Props {
  rows: readonly NoteListRow[]
  total: number
  page: number
  pageSize: number
  currentNoteId: string
  selectedIds: readonly string[]
  loading: boolean
  active: boolean
  onPageChange(page: number): void
  onPageSizeChange(size: number): void
  onActivate(id: string): void
  onToggleSelection(id: string, selected: boolean): void
  onSelectPage(selected: boolean): void
  onClearSelection(): void
  onBatchEdit(): void
  onCreate(format: 'html' | 'plate'): void
  onRefresh(): void
  onRowsPainted?(): void
}

function compareNotes(left: NoteNode, right: NoteNode, sort: Sort) {
  const a = left[sort.key] ?? ''
  const b = right[sort.key] ?? ''
  const order = typeof a === 'number' && typeof b === 'number' ? a - b : String(a).localeCompare(String(b), 'zh-CN', { numeric: true })
  return sort.direction === 'ascending' ? order : -order
}

export function ListNotes(props: Props) {
  const [sort, setSort] = useState<Sort | null>(null)
  const selectPage = useRef<HTMLInputElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const table = useRef<HTMLTableElement>(null)
  const selected = new Set(props.selectedIds)
  const selectedOnPage = props.rows.filter(row => selected.has(row.key)).length
  const allSelected = props.rows.length > 0 && selectedOnPage === props.rows.length
  const rows = sort ? [...props.rows].sort((a, b) => compareNotes(a, b, sort)) : props.rows

  useLayoutEffect(() => {
    if (selectPage.current) selectPage.current.indeterminate = selectedOnPage > 0 && !allSelected
  }, [selectedOnPage, allSelected])

  useLayoutEffect(() => {
    const host = scroller.current!
    const content = table.current!
    const resize = () => { host.dataset.overflow = String(content.offsetHeight > host.clientHeight) }
    const observer = new ResizeObserver(resize)
    observer.observe(host)
    observer.observe(content)
    resize()
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (props.active && !props.loading && props.rows.length) props.onRowsPainted?.()
  }, [props.active, props.loading, props.rows, props.onRowsPainted])

  function sortBy(key: Sort['key']) {
    setSort(current => current?.key !== key ? { key, direction: 'ascending' }
      : current.direction === 'ascending' ? { key, direction: 'descending' } : null)
  }

  return <section className={styles.layout} aria-label="笔记列表">
    <div className={styles.toolbar}>
      <NoteCreateMenu active={props.active} create={props.onCreate} />
      <button type="button" className={styles.button} disabled={props.loading} onClick={props.onRefresh}>重载工作集</button>
      {selected.size > 0 && <div className={styles.bulkActions}>
        <span>已选 {selected.size} 项</span>
        <button type="button" className={styles.button} disabled={!rows.length || allSelected}
          onClick={() => props.onSelectPage(true)}>全选当前页</button>
        <button type="button" className={styles.button} onClick={props.onClearSelection}>清空选择</button>
        <button type="button" className={styles.button} onClick={props.onBatchEdit}>批量编辑</button>
      </div>}
    </div>
    <div className={styles.listSummary}>
      <span>共 {props.total} 条</span>
      {props.total > rows.length && <span>当前显示 {rows.length} 条</span>}
    </div>
    <div className={styles.tableRegion} aria-busy={props.loading}>
      <div className={styles.scroll} ref={scroller}>
        <table className={styles.table} ref={table} aria-label="笔记">
          <colgroup><col style={{ width: 48 }} />
            {columns.map(column => <col key={column.key} style={'width' in column ? { width: column.width } : undefined} />)}
          </colgroup>
          <thead><tr>
            <th scope="col"><input ref={selectPage} type="checkbox" aria-label="全选当前页"
              disabled={props.loading || !rows.length} checked={allSelected} onChange={event => props.onSelectPage(event.target.checked)} /></th>
            {columns.map(column => <th scope="col" key={column.key} aria-sort={sort?.key === column.key ? sort.direction : undefined}>
              <button type="button" className={styles.sortButton} onClick={() => sortBy(column.key)}>
                {column.label}<span aria-hidden="true">{sort?.key === column.key ? sort.direction === 'ascending' ? '↑' : '↓' : '↕'}</span>
              </button>
            </th>)}
          </tr></thead>
          <tbody>
            {rows.map(row => {
              const id = row.key
              const title = row.title || '无标题'
              return <tr key={id} data-current={id === props.currentNoteId ? 'true' : undefined} onClick={() => props.onActivate(id)}>
                <td><input type="checkbox" checked={selected.has(id)} aria-label={`选择 ${title}`} onClick={event => event.stopPropagation()}
                  onChange={event => props.onToggleSelection(id, event.target.checked)} /></td>
                <td><button type="button" className={styles.title} title={title} style={{ color: row.displayColor }}
                  onClick={event => { event.stopPropagation(); props.onActivate(id) }}>{title}</button></td>
                <td style={{ color: row.displayColor, fontWeight: 'bold' }}>{row.categoryLabel}</td>
                <td>{row.noteFormLabel}</td>
                <td>{row.progressLabel}</td>
                <td>{row.weight}</td>
                <td><span className={styles.privateBadge} data-private={row.private_level > 0}>
                  {row.private_level > 0 ? `开(${row.private_level})` : '关'}
                </span></td>
                <td><span className={styles.startBadge} style={row.startAtBadgeStyle}>{row.formattedStartAt}</span></td>
              </tr>
            })}
            {!rows.length && !props.loading && <tr><td className={styles.empty} colSpan={columns.length + 1}>暂无数据</td></tr>}
          </tbody>
        </table>
      </div>
      {props.loading && <div className={styles.loading} role="status">正在加载笔记…</div>}
    </div>
    <div className={styles.pagination}>
      <StandardPagination page={props.page} pageSize={props.pageSize} total={props.total} pageSizeOptions={pageSizeOptions}
        onPageChange={props.onPageChange} onPageSizeChange={props.onPageSizeChange} />
    </div>
  </section>
}
