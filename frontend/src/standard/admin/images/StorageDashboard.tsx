import React, { useCallback, useState } from 'react'
import { fetchStorageDashboard, fetchWorkspaceUsage, type WorkspaceUsageResponse } from '@/api/admin'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { formatChineseCompactNumber as count } from '@/utils/numberFormat'
import { ResourceFeedback, StorageTable, formatSize } from './storageView'

const scopes = [['data_workspace', '数据工作区'], ['source_dir', '源码目录']] as const
type Scope = typeof scopes[number][0]
const healthLabels: Record<string, string> = { healthy: '正常', attention: '关注', problem: '异常' }
const severityLabels: Record<string, string> = { critical: '严重', warning: '注意', info: '提示' }
const sourceLabels: Record<string, string> = { treesize: 'TreeSize', filesystem_scan: '遍历' }

export function StorageDashboard({ revision, openAnalysis, openMaintenance, openTreeSize }: {
  revision: number; openAnalysis: () => void; openMaintenance: () => void; openTreeSize: () => void
}) {
  const [scope, setScope] = useState<Scope>('data_workspace')
  const [dataScan, setDataScan] = useState(0)
  const [sourceScan, setSourceScan] = useState(0)
  const readStats = useCallback((signal: AbortSignal) => fetchStorageDashboard(signal), [revision])
  const readData = useCallback((signal: AbortSignal) => fetchWorkspaceUsage('data_workspace', dataScan > 0, 20, signal), [dataScan])
  const readSource = useCallback((signal: AbortSignal) => fetchWorkspaceUsage('source_dir', sourceScan > 0, 20, signal), [sourceScan])
  const stats = useCatalogResource(readStats)
  const data = useCatalogResource(readData)
  const source = useCatalogResource(readSource)
  const active = scope === 'data_workspace' ? data : source
  const scores = [data.data?.health_score, source.data?.health_score].filter((score): score is number => score !== undefined)
  const score = scores.length ? Math.min(...scores) : stats.data?.health_score

  function rescan(target: Scope) {
    const setAttempt = target === 'data_workspace' ? setDataScan : setSourceScan
    setAttempt(value => value + 1)
  }

  return <section className="storage-panel" aria-label="仪表盘">
    <div className="storage-heading">
      <h2>仪表盘</h2>
      <button type="button" disabled={stats.loading || data.loading || source.loading} onClick={() => {
        stats.retry()
        rescan('data_workspace')
        rescan('source_dir')
      }}>刷新数据</button>
    </div>
    <ResourceFeedback resource={stats} label="附件与笔记统计" />
    <dl className="storage-metrics">
      <div><dt>数据工作区</dt><dd>{data.data ? formatSize(data.data.allocated_size_bytes) : '—'}</dd>
        {data.data && <dd className="storage-secondary">健康 {data.data.health_score}</dd>}
        {stats.data && <dd className="storage-secondary" title={stats.data.attachments_path}>
          含附件 {formatSize(stats.data.total_size_bytes)} · {count(stats.data.total_file_count)} 个
        </dd>}
      </div>
      <div><dt>源码目录</dt><dd>{source.data ? formatSize(source.data.allocated_size_bytes) : '—'}</dd>
        {source.data && <dd className="storage-secondary">健康 {source.data.health_score}</dd>}
      </div>
      <div><dt>笔记总数</dt><dd>{stats.data ? count(stats.data.total_note_count) : '—'}</dd></div>
      <div><dt>目录健康度</dt><dd>{score ?? '—'}</dd>
        {score !== undefined && <dd><progress max={100} value={score} aria-label="目录健康度" /></dd>}
      </div>
    </dl>
    <div className="storage-heading">
      <div className="storage-actions" role="group" aria-label="占用统计范围">
        {scopes.map(([value, label]) => <button key={value} type="button" aria-pressed={scope === value}
          onClick={() => setScope(value)}>{label}</button>)}
      </div>
      <button type="button" disabled={active.loading} onClick={() => rescan(scope)}>重新统计</button>
    </div>
    <ResourceFeedback resource={active} label="目录占用" />
    {active.data && <WorkspaceUsage usage={active.data} openMaintenance={openMaintenance} openTreeSize={openTreeSize} />}
    <div className="storage-actions storage-shortcuts">
      <button type="button" onClick={openAnalysis}>查看大文件</button>
      <button type="button" onClick={openMaintenance}>附件孤儿清理</button>
      <button type="button" onClick={openTreeSize}>TreeSize 详查</button>
    </div>
  </section>
}

function WorkspaceUsage({ usage, openMaintenance, openTreeSize }: {
  usage: WorkspaceUsageResponse; openMaintenance: () => void; openTreeSize: () => void
}) {
  const elapsed = usage.elapsed_ms < 1000 ? `${Math.round(usage.elapsed_ms)}ms` : `${(usage.elapsed_ms / 1000).toFixed(1)}s`
  return <>
    <h3>{usage.label} Top 占用</h3>
    <p className="storage-path">{usage.root_path}</p>
    <p>{usage.expected_role}</p>
    <dl className="storage-metrics storage-details">
      <div><dt>健康</dt><dd>{healthLabels[usage.health_status] ?? usage.health_status} {usage.health_score}</dd></div>
      <div><dt>磁盘占用</dt><dd>{formatSize(usage.allocated_size_bytes)}</dd></div>
      <div><dt>逻辑大小</dt><dd>{formatSize(usage.logical_size_bytes)}</dd></div>
      <div><dt>文件</dt><dd>{count(usage.file_count)}</dd></div>
      <div><dt>目录</dt><dd>{count(usage.directory_count)}</dd></div>
      {usage.inaccessible_count > 0 && <div><dt>跳过</dt><dd>{count(usage.inaccessible_count)}</dd></div>}
      <div><dt>统计耗时</dt><dd>{elapsed}</dd></div>
      <div><dt>来源</dt><dd>{sourceLabels[usage.source] ?? (usage.source || '—')}</dd></div>
    </dl>
    {!!usage.health_issues.length && <>
      <h3>健康问题</h3>
      <StorageTable label="健康问题">
        <thead><tr><th>级别</th><th>问题</th><th>影响</th><th>判断依据</th></tr></thead>
        <tbody>{usage.health_issues.map(issue => <tr key={issue.id}>
          <td>{severityLabels[issue.severity] ?? issue.severity}</td><td>{issue.title}</td>
          <td>{issue.size_bytes ? formatSize(issue.size_bytes) : '—'}</td><td>{issue.detail}</td>
        </tr>)}</tbody>
      </StorageTable>
    </>}
    {!!usage.slimming_candidates.length && <>
      <h3>瘦身候选</h3>
      <StorageTable label="瘦身候选">
        <thead><tr><th>对象</th><th>磁盘占用</th><th>风险</th><th>处理逻辑</th><th>操作</th></tr></thead>
        <tbody>{usage.slimming_candidates.slice(0, 12).map(item => <tr key={item.id}>
          <td>{item.title}</td><td>{formatSize(item.allocated_size_bytes)}</td>
          <td>{item.risk === 'low' ? '低' : '需确认'}</td><td>{item.detail}</td>
          <td><button type="button" onClick={item.cleanup_kind === 'optimize_orphans' || item.category === 'attachments'
            ? openMaintenance : openTreeSize}>{item.action_label || '查看'}</button></td>
        </tr>)}</tbody>
      </StorageTable>
    </>}
    <StorageTable label="目录占用排行">
      <thead><tr><th>名称</th><th>磁盘占用</th><th>逻辑大小</th><th>文件</th><th>目录</th><th>路径</th></tr></thead>
      <tbody>{usage.top_entries.map(entry => <tr key={entry.path}>
        <td>{entry.name}</td><td>{formatSize(entry.allocated_size_bytes)}</td><td>{formatSize(entry.logical_size_bytes)}</td>
        <td>{count(entry.file_count)}</td><td>{count(entry.directory_count)}</td><td>{entry.path}</td>
      </tr>)}</tbody>
    </StorageTable>
  </>
}
