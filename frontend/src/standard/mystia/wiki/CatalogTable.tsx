import React from 'react'
import { assetUrl, cookerIcon, previewImage, rowKey, tableColumns, type Row, type TabConfig } from './catalogModel'

interface Props {
  tab: TabConfig
  rows: Row[]
  selected?: Row
  loading: boolean
  sortBy: string
  sortOrder: 'asc' | 'desc' | ''
  select: (identity: string) => void
  sort: (key: string) => void
}

export function CatalogTable({ tab, rows, selected, loading, sortBy, sortOrder, select, sort }: Props) {
  const columns = tableColumns(tab)
  return <table aria-label={`${tab.label}列表`} aria-busy={loading}>
    <colgroup><col className="thumb-col" />{columns.map(column => <col key={column.key} className="data-col" />)}<col className="fill-col" /></colgroup>
    <thead><tr><th className="thumb-head" scope="col">图</th>{columns.map(column => {
      const key = column.sortKey
      const order = key && key === sortBy ? sortOrder : ''
      return <th key={column.key} scope="col" aria-sort={order ? order === 'asc' ? 'ascending' : 'descending' : undefined}>
        {key ? <button type="button" className={`sort-button${order ? ' active' : ''}`} onClick={() => sort(key)}>
          <span>{column.label}</span><span className="sort-mark" aria-hidden="true">{order === 'asc' ? '↑' : order === 'desc' ? '↓' : '↕'}</span>
        </button> : column.label}
      </th>
    })}<td className="fill-cell" aria-hidden="true" /></tr></thead>
    <tbody>{rows.map((row, index) => {
      const identity = rowKey(row)
      const preview = assetUrl(previewImage(row, tab))
      const cooker = assetUrl(cookerIcon(row))
      const active = selected === row
      return <tr key={`${identity}:${index}`} className={active ? 'selected' : undefined} onClick={() => select(identity)}>
        <td className="thumb-cell">{preview ? <img src={preview} alt="" loading="lazy" /> : tab.assetMode === 'audio' && <span className="audio-mark" aria-hidden="true">♪</span>}</td>
        {columns.map(column => {
          const content = column.text(row)
          return <td key={column.key} className={column.className}>
            {column.key === 'name' ? <button type="button" className="wiki-row-button" aria-pressed={active}
              onClick={event => { event.stopPropagation(); select(identity) }}>{content}</button>
              : column.key === 'cooker_name' ? <span className="cooker-cell">{cooker && <img src={cooker} alt="" loading="lazy" />}<span>{content}</span></span>
                : content}
          </td>
        })}<td className="fill-cell" aria-hidden="true" />
      </tr>
    })}{rows.length === 0 && <tr><td colSpan={columns.length + 2}><span role="status">{loading ? '正在读取图鉴…' : '没有符合条件的图鉴条目'}</span></td></tr>}</tbody>
  </table>
}
