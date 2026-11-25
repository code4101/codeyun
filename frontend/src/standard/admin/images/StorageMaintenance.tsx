import React, { useCallback, useState, type FormEvent } from 'react'
import {
  fetchMaintenanceStatus, fetchOrphanImages, fetchScheduleConfig, updateScheduleConfig,
  runStorageCleanup, fixBrokenLinks, deleteOrphanImages, type ScheduleConfig,
} from '@/api/admin'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { DeadLinksTable, FilesTable } from './ResourceTables'
import { ResourceFeedback, formatSize } from './storageView'

const GiB = 1024 ** 3
const cleanupMessages: Record<string, string> = {
  under_limit: '当前未超过空间上限',
  no_eligible_trash: '没有符合宽限期的旧回收站资源',
  cleanup_disabled: '自动清理未启用',
}

export default function StorageMaintenance({ revision, onChange }: { revision: number; onChange: () => void }) {
  const readStatus = useCallback((signal: AbortSignal) => fetchMaintenanceStatus(signal), [revision])
  const readOrphans = useCallback((signal: AbortSignal) => fetchOrphanImages(signal), [revision])
  const status = useCatalogResource(readStatus)
  const orphans = useCatalogResource(readOrphans)
  const schedule = useCatalogResource(fetchScheduleConfig)
  const action = useCatalogAction()
  const filenames = orphans.data?.orphans.map(image => image.filename) ?? []

  function removeOrphans() {
    if (!filenames.length || action.busy || !window.confirm(`确定永久删除 ${filenames.length} 个孤儿文件？`)) return
    void action.run(async signal => {
      const result = await deleteOrphanImages(filenames, signal)
      if (!signal.aborted) onChange()
      const failures = result.errors?.length ?? 0
      return failures ? `删除 ${result.deleted_count} 个文件，${failures} 个失败` : `成功删除 ${result.deleted_count} 个文件`
    })
  }

  function repairLinks() {
    void action.run(async signal => {
      const result = await fixBrokenLinks(signal)
      if (!signal.aborted) onChange()
      return result.message
    })
  }

  return <section className="storage-panel" aria-label="维护治理">
    <div className="storage-heading">
      <h2>维护治理</h2>
      <button type="button" disabled={action.busy || status.loading || orphans.loading || schedule.loading} onClick={() => {
        status.retry()
        orphans.retry()
        schedule.retry()
      }}>刷新数据</button>
    </div>
    {action.error && <p role="alert">{action.error}</p>}
    {action.notice && <p role="status">{action.notice}</p>}
    <ResourceFeedback resource={schedule} label="自动化配置" />
    {schedule.data && <ScheduleEditor initial={schedule.data} action={action} onChange={onChange} />}
    <div className="storage-columns">
      <section>
        <div className="storage-heading">
          <h3>孤儿文件清理</h3>
          <button type="button" className="storage-danger" disabled={action.busy || !filenames.length} onClick={removeOrphans}>清理</button>
        </div>
        {status.data && <p>发现 {formatChineseCompactNumber(status.data.orphan_count)} 个 · {formatSize(status.data.orphan_size)}</p>}
        <ResourceFeedback resource={orphans} label="孤儿文件" />
        {orphans.data && <FilesTable label="孤儿文件" rows={orphans.data.orphans} />}
      </section>
      <section>
        <div className="storage-heading">
          <h3>死链修复</h3>
          {!!status.data?.fixable_links.length && <button type="button" disabled={action.busy} onClick={repairLinks}>
            立即修复全部 ({status.data.fixable_links.length})
          </button>}
        </div>
        <ResourceFeedback resource={status} label="维护状态" />
        {status.data && <DeadLinksTable rows={status.data.dead_links} />}
      </section>
    </div>
  </section>
}

function ScheduleEditor({ initial, action, onChange }: {
  initial: ScheduleConfig; action: ReturnType<typeof useCatalogAction>; onChange: () => void
}) {
  const [config, setConfig] = useState(initial)
  const [limit, setLimit] = useState(() => String(initial.max_storage_bytes / GiB))
  const [grace, setGrace] = useState(() => String(initial.trash_grace_days))

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const cleanup = ((event.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null)?.value === 'cleanup'
    if (cleanup && !window.confirm('如果当前空间超过上限，将永久清理超过宽限期的旧回收站资源。')) return
    const payload = { ...config, max_storage_bytes: Math.round(Number(limit) * GiB), trash_grace_days: Number(grace) }
    void action.run(async signal => {
      const saved = await updateScheduleConfig(payload, signal)
      if (signal.aborted) return
      setConfig(saved)
      setLimit(String(saved.max_storage_bytes / GiB))
      setGrace(String(saved.trash_grace_days))
      if (!cleanup) return '配置已保存'
      const result = await runStorageCleanup({ dry_run: false, force: false }, signal)
      if (!signal.aborted) onChange()
      return result.purged_count > 0 ? `已清理 ${result.purged_count} 个旧回收站资源`
        : cleanupMessages[result.skipped_reason] ?? '检查完成'
    })
  }

  return <form className="storage-schedule" onSubmit={submit}>
    <h3>自动化配置</h3>
    <fieldset disabled={action.busy}>
      <label><input type="checkbox" checked={config.enabled}
        onChange={event => setConfig({ ...config, enabled: event.currentTarget.checked })} />启用定期分析</label>
      <label>执行计划 (Cron)<input required value={config.cron_expression} placeholder="0 1 * * *"
        onChange={event => setConfig({ ...config, cron_expression: event.currentTarget.value })} /></label>
      <label><input type="checkbox" checked={config.cleanup_enabled}
        onChange={event => setConfig({ ...config, cleanup_enabled: event.currentTarget.checked })} />自动清理回收站</label>
      <label>空间上限 (GiB)<input type="number" min="0" step="any" required value={limit}
        onChange={event => setLimit(event.currentTarget.value)} /></label>
      <label>宽限 (天)<input type="number" min="0" step="any" required value={grace}
        onChange={event => setGrace(event.currentTarget.value)} /></label>
      <label><input type="checkbox" checked={config.vacuum_sqlite}
        onChange={event => setConfig({ ...config, vacuum_sqlite: event.currentTarget.checked })} />VACUUM</label>
      <button type="submit" value="save">保存配置</button>
      <button type="submit" value="cleanup">立即检查</button>
    </fieldset>
    <small>执行计划按分钟、小时、日、月、星期填写。</small>
  </form>
}
