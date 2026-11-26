import React, { useLayoutEffect, useRef, type CSSProperties, type ReactNode } from 'react'
import { StandardPagination } from '@/components/StandardPagination.tsx'
import { registerContextMenuSurface } from '@/utils/contextMenu'
import { formatSignificantUnitNumber } from './trendPresentation'
import type { FreebillCategoryBranchSortBy, FreebillCategoryPathItem, FreebillCategoryStat, FreebillRecord, FreebillSortOrder } from '@/api/freebill'
import './freebillCategories.css'

type CategoryPath = FreebillCategoryPathItem[]

export type CategoryTreeRow = {
  key: string
  depth: number
  item: FreebillCategoryStat
  path: CategoryPath
}
export type CategoryMatrixCellEntry = {
  key: string
  direction: string
  item: FreebillCategoryStat
  path: CategoryPath
  value: number
  rows: CategoryTreeRow[]
}
export type CategoryMatrixCell = { key: string; entries: CategoryMatrixCellEntry[] }
export type CategoryMatrixRow = {
  key: string
  nature: string
  item: FreebillCategoryStat
  path: CategoryPath
  value: number
  cells: CategoryMatrixCell[]
}
export type CategoryDetailSortState = { field: FreebillCategoryBranchSortBy; order: FreebillSortOrder }

export interface CategoryBranchDetailView {
  loading: boolean
  loaded: boolean
  page: number
  pageSize: number
  total: number
  items: readonly FreebillRecord[]
  error: string
}

interface DetailColumn {
  key: string
  label: string
  value: (record: FreebillRecord) => string | number | null | undefined
}

interface CategoryDetailProps {
  label: string
  state: CategoryBranchDetailView | undefined
  sort: CategoryDetailSortState
  columns: readonly DetailColumn[]
  onClose: () => void
  onSort: (field: FreebillCategoryBranchSortBy) => void
  onPage: (page: number) => void
  onEdit: (record: FreebillRecord) => void
}

export interface FreebillCategoriesProps {
  directions: readonly string[]
  rows: readonly CategoryMatrixRow[]
  referenceValue: number
  detail?: CategoryDetailProps
  natureColor: (nature: string, value: number) => string
  directionColor: (nature: string, direction: string) => string
  isSelected: (path: CategoryPath) => boolean
  isExpanded: (path: CategoryPath) => boolean
  hasChildren: (item: FreebillCategoryStat) => boolean
  remainderTitle: (item: FreebillCategoryStat) => string | undefined
  onToggle: (path: CategoryPath) => void
  onSelect: (path: CategoryPath, item: FreebillCategoryStat) => void
  onEditBranch: (path: CategoryPath, item: FreebillCategoryStat) => void
}

interface TrackProps {
  label: string
  className?: string
  selected?: boolean
  color: string
  value: number
  referenceValue: number
  showColor?: boolean
  onClick: () => void
  onEdit?: () => void
}

function formatNumber(value: number) {
  return Number(value || 0).toLocaleString()
}

function formatCategoryBarLabel(value: number) {
  return formatSignificantUnitNumber(Number(value || 0))
}

export function formatCategoryDetailTime(value: string | null | undefined) {
  const text = (value || '').trim()
  return text ? text.slice(0, 16).replace(/-/g, '/') : '-'
}

function formatCategoryDetailText(value: string | number | null | undefined) {
  return String(value ?? '').trim() || '-'
}

function formatCategoryDetailAmount(value: number | null | undefined) {
  const numberValue = Number(value || 0)
  const normalized = Object.is(numberValue, -0) ? 0 : numberValue
  return normalized.toFixed(2)
}

function barWidth(value: number, maxValue: number) {
  const numberValue = Math.abs(Number(value || 0))
  if (!maxValue || numberValue <= 0) return '0%'
  return `${Math.max(4, Math.min(100, Math.round((numberValue / maxValue) * 100)))}%`
}

function CategoryTrack({ label, className = '', selected, color, value, referenceValue, showColor, onClick, onEdit }: TrackProps) {
  const style = {
    '--category-bar-width': barWidth(value, referenceValue),
    '--category-bar-color': color,
  } as CSSProperties
  return <div className={['category-track', className, selected && 'is-selected'].filter(Boolean).join(' ')} style={style}
    onClick={onClick} onContextMenu={event => {
      event.preventDefault()
      event.stopPropagation()
      onEdit?.()
    }}>
    <i className="category-bar" />
    <span className="category-name-label">
      {showColor && <span className="category-direction-swatch" style={{ backgroundColor: color }} />}
      <span className="category-name-text">{label}</span>
      <span className="category-value-text">{formatCategoryBarLabel(value)}</span>
    </span>
  </div>
}

function CategoryDetail({ label, state, sort, columns, onClose, onSort, onPage, onEdit }: CategoryDetailProps) {
  function columnHeader(field: FreebillCategoryBranchSortBy, title: string, className?: string) {
    const active = sort.field === field
    return <th className={className} aria-sort={active ? (sort.order === 'asc' ? 'ascending' : 'descending') : undefined}>
      <button type="button" className={`category-detail-sort-button${active ? ' is-active' : ''}`}
        disabled={state?.loading} onClick={() => onSort(field)}>
        {title}<span>{active ? (sort.order === 'asc' ? '↑' : '↓') : ''}</span>
      </button>
    </th>
  }

  let content: ReactNode
  if (!state || state.loading) content = <div className="category-detail-status">加载中...</div>
  else if (state.error) content = <div className="category-detail-status is-error">{state.error}</div>
  else if (!state.loaded) content = <div className="category-detail-status">加载中...</div>
  else if (!state.items.length) content = <div className="category-detail-status">暂无明细</div>
  else content = <table className="category-detail-table category-detail-fixed-table">
    <thead><tr>
      {columnHeader('create_time', '交易时间')}
      {columnHeader('source', '来源')}
      {columnHeader('amount', '金额', 'amount-cell')}
      {columns.map(column => <th key={column.key}>{column.label}</th>)}
      {columnHeader('product_name', '商品')}
      {columnHeader('remark', '备注')}
    </tr></thead>
    <tbody>{state.items.map(record => <tr key={record.id} title="右键修改"
      className={`category-detail-row${record.has_record_override ? ' has-manual-override' : ''}`}
      onContextMenu={event => {
        event.preventDefault()
        onEdit(record)
      }}>
      <td>{formatCategoryDetailTime(record.create_time)}</td>
      <td>{formatCategoryDetailText(record.source)}</td>
      <td className="amount-cell">{formatCategoryDetailAmount(record.amount)}</td>
      {columns.map(column => <td key={column.key}>{formatCategoryDetailText(column.value(record))}</td>)}
      <td>{formatCategoryDetailText(record.product_name)}</td>
      <td>{formatCategoryDetailText(record.remark)}</td>
    </tr>)}</tbody>
  </table>

  return <div className="category-detail-panel">
    <div className="category-detail-panel-title">
      <div>
        <strong>{label}</strong>
        {state && <span>共 {formatNumber(state.total)} 条，每页 {state.pageSize} 条</span>}
      </div>
      <button type="button" className="category-detail-close" title="关闭明细" onClick={onClose}>×</button>
    </div>
    {content}
    {state && state.total > state.pageSize && <div className="category-detail-pagination">
      <span>每页 {state.pageSize} 条</span>
      <StandardPagination page={state.page} pageSize={state.pageSize} total={state.total}
        showPageSize={false} onPageChange={onPage} />
    </div>}
  </div>
}

export function FreebillCategories({
  directions, rows, referenceValue, detail, natureColor, directionColor, isSelected, isExpanded,
  hasChildren, remainderTitle, onToggle, onSelect, onEditBranch,
}: FreebillCategoriesProps) {
  const panel = useRef<HTMLElement>(null)
  useLayoutEffect(() => {
    if (panel.current) return registerContextMenuSurface(panel.current, { selector: '.category-track, .category-detail-row' })
  }, [])

  function renderTreeRow({ key, depth, item, path }: CategoryTreeRow, color: string) {
    const remainder = item.is_remainder
    const expanded = isExpanded(path)
    return <div key={key} className={`category-row category-tree-row${remainder ? ' is-remainder' : isSelected(path) ? ' is-selected' : ''}`}
      style={{ paddingLeft: `${depth * 18}px` }} title={remainderTitle(item)}>
      {hasChildren(item)
        ? <button type="button" className="category-toggle" title={expanded ? '收起' : '展开'}
          aria-expanded={expanded} onClick={() => onToggle(path)}>{expanded ? '-' : '+'}</button>
        : <span className="category-toggle-placeholder" />}
      <CategoryTrack label={item.name} color={color} value={item.value} referenceValue={referenceValue}
        onClick={() => remainder ? onToggle(path) : onSelect(path, item)}
        onEdit={remainder ? undefined : () => onEditBranch(path, item)} />
    </div>
  }

  return <section className="category-panel" ref={panel}>
    <div className="category-title">
      <h2>分类</h2>
      <span>类型 × 收支 / 分类 / 交易对方</span>
    </div>
    {rows.length ? <div className="category-matrix-scroll">
      <table className="category-matrix-table">
        <thead><tr>
          <th className="category-matrix-type-header">类型</th>
          {directions.map(direction => <th key={direction} className="category-matrix-direction-header">{direction}</th>)}
        </tr></thead>
        <tbody>{rows.map(row => <tr key={row.key}>
          <th className="category-matrix-type-cell">
            <CategoryTrack className="category-matrix-type-track" label={row.nature} selected={isSelected(row.path)}
              color={natureColor(row.nature, row.value)} value={row.value} referenceValue={referenceValue} showColor
              onClick={() => onSelect(row.path, row.item)} onEdit={() => onEditBranch(row.path, row.item)} />
          </th>
          {row.cells.map(cell => <td key={cell.key} className="category-matrix-cell">
            {cell.entries.length ? cell.entries.map(entry => {
              const color = directionColor(row.nature, entry.direction)
              return <div key={entry.key} className="category-cell-entry">
                <CategoryTrack className="category-matrix-cell-summary" label={entry.direction} selected={isSelected(entry.path)}
                  color={color} value={entry.value} referenceValue={referenceValue}
                  onClick={() => onSelect(entry.path, entry.item)} onEdit={() => onEditBranch(entry.path, entry.item)} />
                {!!entry.rows.length && <div className="category-list category-cell-tree">
                  {entry.rows.map(branch => renderTreeRow(branch, color))}
                </div>}
              </div>
            }) : <div className="category-matrix-empty">无</div>}
          </td>)}
        </tr>)}</tbody>
      </table>
    </div> : <div className="empty-inline">暂无分类</div>}
    {detail && <CategoryDetail {...detail} />}
  </section>
}

