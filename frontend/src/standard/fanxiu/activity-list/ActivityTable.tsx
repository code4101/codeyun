import React, { useLayoutEffect, useRef, type MouseEvent } from 'react'
import type { FanxiuActivityItem } from '@/api/fanxiu/activities'
import { activityCrossCounts, activityDatePatch, activityEnded, normalizeActivityName, weekdayLabel } from './activityList'

interface TableProps {
  rows: FanxiuActivityItem[]
  today: string
  canEdit: boolean
  editedId: string
  selectedId?: string
  setEditedId: (id: string) => void
  selectRow: (row: FanxiuActivityItem) => void
  updateRow: (id: string, patch: Partial<FanxiuActivityItem>, sort?: boolean) => void
  openMenu: (row: FanxiuActivityItem, event: MouseEvent<HTMLTableRowElement>) => void
}

function ActivityName({ row, editing, canEdit, setEditedId, updateRow }: {
  row: FanxiuActivityItem
  editing: boolean
  canEdit: boolean
  setEditedId: TableProps['setEditedId']
  updateRow: TableProps['updateRow']
}) {
  const input = useRef<HTMLInputElement>(null)
  useLayoutEffect(() => {
    if (!editing) return
    input.current?.focus()
    input.current?.select()
  }, [editing])

  if (!canEdit || (!editing && row.name.trim())) return <button
    className="activity-name-display"
    type="button"
    onDoubleClick={event => {
      if (!canEdit) return
      event.stopPropagation()
      setEditedId(row.id)
    }}
  >{row.name || '-'}</button>

  return <input ref={input} value={row.name} className="activity-name-input" aria-label="活动名称" placeholder="输入名称"
    onClick={event => { event.stopPropagation(); if (!editing) setEditedId(row.id) }}
    onChange={event => updateRow(row.id, { name: event.currentTarget.value })}
    onBlur={event => {
      updateRow(row.id, normalizeActivityName(event.currentTarget.value, row.cross_count))
      if (editing) setEditedId('')
    }}
    onKeyDown={event => {
      if (event.key !== 'Enter' && event.key !== 'Escape') return
      event.stopPropagation()
      event.preventDefault()
      event.currentTarget.blur()
    }}
  />
}

function DateCell({ row, field, canEdit, updateRow }: {
  row: FanxiuActivityItem
  field: 'start_date' | 'end_date'
  canEdit: boolean
  updateRow: TableProps['updateRow']
}) {
  const label = field === 'start_date' ? '开始日期' : '结束日期'
  return <>
    <td>{canEdit
      ? <input type="date" aria-label={label} value={row[field]} onClick={event => event.stopPropagation()}
        onChange={event => updateRow(row.id, activityDatePatch(row, field, event.currentTarget.value), true)} />
      : row[field]}</td>
    <td>{weekdayLabel(row[field])}</td>
  </>
}

const headers = ['编号', '名称', '跨数', '开始日期', '开始周几', '结束日期', '结束周几']

export function ActivityTable(props: TableProps) {
  const { rows, today, canEdit, editedId, selectedId, setEditedId, selectRow, updateRow, openMenu } = props
  return <div className="activity-table-scroll" role="region" aria-label="活动" tabIndex={0}>
    <table className="activity-table">
      <thead><tr>{headers.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>
        {!rows.length && <tr><td colSpan={headers.length} className="activity-table-empty">暂无活动</td></tr>}
        {rows.map((row, index) => <tr key={row.id}
          data-selected={selectedId === row.id || undefined}
          data-ended={activityEnded(row, today) || undefined}
          onClick={() => {
            selectRow(row)
            if (canEdit && !row.name.trim()) setEditedId(row.id)
          }}
          onContextMenu={canEdit ? event => openMenu(row, event) : undefined}
        >
          <td>{index + 1}</td>
          <td><ActivityName row={row} canEdit={canEdit} editing={editedId === row.id}
            setEditedId={setEditedId} updateRow={updateRow} /></td>
          <td>{canEdit ? <select aria-label="跨数" value={row.cross_count} onClick={event => event.stopPropagation()}
            onChange={event => updateRow(row.id, { cross_count: Number(event.currentTarget.value) })}>
            {activityCrossCounts.map(count => <option key={count} value={count}>{count}跨</option>)}
          </select> : `${row.cross_count}跨`}</td>
          <DateCell row={row} field="start_date" canEdit={canEdit} updateRow={updateRow} />
          <DateCell row={row} field="end_date" canEdit={canEdit} updateRow={updateRow} />
        </tr>)}
      </tbody>
    </table>
  </div>
}
