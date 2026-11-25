import React, { Fragment } from 'react'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { StandardPagination } from '@/components/StandardPagination'
import type { DeviceDuplicateAnalysis, DeviceFileSelector } from '@/api/deviceFiles'
import { DuplicateControls } from './DuplicateControls'
import { pageSize } from './duplicateSettings'
import { formatBytes, formatTime } from './storageModel'
import { useDuplicateAnalysis } from './useDuplicateAnalysis'
import './storageDuplicates.css'

function statusText(task: DeviceDuplicateAnalysis) {
  if (task.status === 'queued') return '排队'
  if (task.status === 'failed') return '失败'
  if (task.running) return task.message || '分析中'
  return task.stage === 'cached' ? task.message || '缓存' : '完成'
}

export default function StorageDuplicateAnalysis({ entryId, request }: { entryId: string; request: DeviceFileSelector }) {
  const { settings, update, listing, busy, error, analyze } = useDuplicateAnalysis(entryId, request)
  const path = listing?.absolute_path || listing?.path || request.absolute_path || request.path || '根目录'
  const source = listing?.source === 'everything' ? 'Everything' : listing?.source === 'filesystem' ? '遍历' : listing?.source || '—'
  return <section className="storage-duplicates" aria-label="重复文件分析">
    <DuplicateControls settings={settings} update={update} busy={busy} analyze={() => void analyze()} />
    <StandardPagination page={listing?.page ?? 1} pageSize={listing?.page_size || pageSize}
      total={listing?.total_groups ?? 0} showPageSize={false} disabled={busy}
      onPageChange={page => { if (listing?.task_id) void analyze(page, listing.task_id) }} />
    {listing && <dl className="duplicate-summary" aria-label="分析摘要">
      {Object.entries({ 范围: path, 重复组: listing.total_groups, 重复文件: listing.duplicate_file_count,
        可释放: formatBytes(listing.total_reclaimable_bytes), 已扫描: listing.scanned_file_count,
        候选: listing.candidate_file_count, 状态: statusText(listing), 来源: source }).map(([name, value]) =>
        <div key={name}><dt>{name}</dt><dd title={String(value)}>{value}</dd></div>)}
      {listing.hit_scan_limit && <div><dt>未完成</dt><dd>已达到扫描上限</dd></div>}
    </dl>}
    {error ? <p role="alert">{error}</p> : !listing ? <p>{busy ? '正在开始分析…' : '设置规则后开始分析。'}</p>
      : listing.groups.length === 0 ? <p>{busy ? '正在扫描文件…' : '当前页没有重复文件组。'}</p>
      : <CatalogViewport label="重复文件列表" className="duplicate-results">
        <table aria-label="重复文件组">
          <thead><tr>{['组 / 文件', '单文件', '整组', '可释放', '数量', '修改时间', '路径']
            .map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
          <tbody>{listing.groups.map(group => <Fragment key={group.id}>
            <tr className="duplicate-group-row">
              <th scope="row" title={group.key_label}>{group.key_label}</th>
              <td>{formatBytes(group.file_size)}</td><td>{formatBytes(group.group_total_bytes)}</td>
              <td>{formatBytes(group.reclaimable_bytes)}</td><td>{group.file_count}</td><td>—</td><td>—</td>
            </tr>
            {group.files.map(file => <tr key={file.absolute_path || file.path}>
              <td className="duplicate-file" title={file.name}>{file.name}</td>
              <td>{formatBytes(file.size)}</td><td>—</td><td>—</td><td>1</td>
              <td>{formatTime(file.modified_at)}</td><td title={file.absolute_path || file.path}>{file.absolute_path || file.path}</td>
            </tr>)}
          </Fragment>)}</tbody>
        </table>
      </CatalogViewport>}
  </section>
}
