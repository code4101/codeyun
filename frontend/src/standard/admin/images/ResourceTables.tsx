import React, { useState, type ReactNode } from 'react'
import type { DeadLink, TopFile, TopNode } from '@/api/admin'
import { StorageDialog, StorageTable, formatSize } from './storageView'

type Column<Row> = {
  title: string
  cell: (row: Row) => ReactNode
  sort?: (row: Row) => string | number | null
}

function date(value: number) {
  return value ? new Date(value * 1000).toLocaleString() : '—'
}

function ResourceTable<Row>({ rows, columns, label, initialSort, descending = true }: {
  rows: Row[]; columns: Column<Row>[]; label: string; initialSort: string; descending?: boolean
}) {
  const [sort, setSort] = useState({ title: initialSort, descending })
  const valueOf = columns.find(column => column.title === sort.title)?.sort
  const indexed = rows.map((row, index) => ({ row, index }))
  if (valueOf) indexed.sort(({ row: a }, { row: b }) => {
    const left = valueOf(a)
    const right = valueOf(b)
    if (left === null) return right === null ? 0 : 1
    if (right === null) return -1
    const order = typeof left === 'number' && typeof right === 'number'
      ? left - right : String(left).localeCompare(String(right), undefined, { sensitivity: 'base' })
    return sort.descending ? -order : order
  })
  const direction = sort.descending ? 'descending' : 'ascending'
  if (!rows.length) return <p>暂无数据</p>

  return <StorageTable label={label}>
    <thead><tr>{columns.map(column => <th scope="col" key={column.title}
      aria-sort={sort.title === column.title ? direction : undefined}>
      {column.sort ? <button type="button" onClick={() => setSort(current => ({
        title: column.title, descending: current.title === column.title ? !current.descending : false,
      }))}>{column.title}{sort.title === column.title && <span aria-hidden="true"> {sort.descending ? '↓' : '↑'}</span>}</button>
        : column.title}
    </th>)}</tr></thead>
    <tbody>{indexed.map(({ row, index }) => <tr key={index}>
      {columns.map(column => <td key={column.title}>{column.cell(row)}</td>)}
    </tr>)}</tbody>
  </StorageTable>
}

export function FilesTable({ rows, label, optimize }: {
  rows: TopFile[]; label: string; optimize?: (row: TopFile) => void
}) {
  const [preview, setPreview] = useState<TopFile | null>(null)
  const columns: Column<TopFile>[] = [
    { title: '预览', cell: row => row.url && <button type="button" className="storage-thumbnail" aria-label={`预览 ${row.filename}`}
      onClick={() => setPreview(row)}><img src={row.url} alt="" loading="lazy" /></button> },
    { title: '文件名', cell: row => row.filename, sort: row => row.filename },
    { title: 'ID', cell: row => row.device_file_id ?? '—', sort: row => row.device_file_id },
    { title: '大小', cell: row => formatSize(row.size), sort: row => row.size },
    { title: '时间', cell: row => date(row.mtime), sort: row => row.mtime },
  ]
  if (optimize) columns.push({
    title: '操作', cell: row => <button type="button" onClick={() => optimize(row)} aria-label={`优化 ${row.filename}`}>优化</button>,
  })
  return <>
    <ResourceTable rows={rows} columns={columns} label={label} initialSort="大小" />
    {preview && <StorageDialog title={preview.filename} onClose={() => setPreview(null)}>
      <img className="storage-full-image" src={preview.url} alt={preview.filename} />
    </StorageDialog>}
  </>
}

export function NodesTable({ rows }: { rows: TopNode[] }) {
  return <ResourceTable rows={rows} initialSort="大小" label="笔记正文大节点" columns={[
    { title: '标题', cell: row => row.title, sort: row => row.title },
    { title: 'ID', cell: row => row.id ?? '—' },
    { title: '大小', cell: row => formatSize(row.size), sort: row => row.size },
    { title: '时间', cell: row => date(row.updated_at), sort: row => row.updated_at },
  ]} />
}

export function DeadLinksTable({ rows }: { rows: DeadLink[] }) {
  return <ResourceTable rows={rows} initialSort="笔记标题" descending={false} label="死链" columns={[
    { title: '笔记标题', cell: row => row.note_title, sort: row => row.note_title },
    { title: '失效链接', cell: row => row.link },
  ]} />
}
