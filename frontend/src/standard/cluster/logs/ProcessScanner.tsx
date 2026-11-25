import React, { useCallback, useLayoutEffect, useRef } from 'react'
import api, { getDeviceEntryPath } from '@/api'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { formatBytes, formatTime } from './runtimeDetail'
import { fetchRelatedProcesses, taskPath } from './useRuntimeDetail'

export function ProcessScanner({ entryId, taskId, close, onAssociated }: {
  entryId: string; taskId: string; close: () => void; onAssociated: (pid: number) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const request = useCallback((signal: AbortSignal) => fetchRelatedProcesses(entryId, taskId, signal), [entryId, taskId])
  const processes = useCatalogResource(request)
  const action = useCatalogAction()
  useLayoutEffect(() => { dialog.current?.showModal() }, [])

  function associate(pid: number) {
    if (!window.confirm(`将当前任务关联到进程 PID ${pid}？这将更新任务的命令、工作目录等信息，并以该进程为准进行监控。`)) return
    void action.run(async signal => {
      await api.post(taskPath(entryId, taskId, '/associate'), { pid }, { signal })
      if (!signal.aborted) onAssociated(pid)
    })
  }

  function terminate(pid: number) {
    if (!window.confirm(`强制结束进程 PID ${pid}？`)) return
    void action.run(async signal => {
      await api.post(getDeviceEntryPath(entryId, '/task/process/kill'), { pid }, { signal })
      signal.throwIfAborted()
      processes.retry()
      return `已结束进程 PID ${pid}`
    })
  }

  return <dialog ref={dialog} className="runtime-process-dialog" aria-label="同名进程检测" onClose={close}>
    <h2>同名进程检测</h2>
    <p>与当前任务命令相似的进程</p>
    {!!processes.data?.length && <p>可执行文件 {processes.data[0].exe || processes.data[0].name}</p>}
    {(processes.error || action.error) && <p role="alert">{processes.error || action.error}</p>}
    {action.notice && <p role="status">{action.notice}</p>}
    {processes.loading && <p role="status">正在扫描进程</p>}
    {processes.data?.length === 0 && <p>没有匹配的进程</p>}
    {!!processes.data?.length && <CatalogViewport className="runtime-process-viewport" label="匹配进程">
      <table>
        <thead><tr><th>PID</th><th>命令行</th><th>启动时间</th><th>内存</th><th>匹配度</th><th>操作</th></tr></thead>
        <tbody>{processes.data.map(process => <tr key={process.pid}>
          <td>{process.pid}</td><td title={process.cmdline}>{process.cmd_args || process.cmdline}</td>
          <td>{formatTime(process.started_at)}</td><td>{formatBytes(process.memory_rss)}</td>
          <td>{process.score >= 3 ? '完全' : process.score === 2 ? '部分' : '名称'}</td>
          <td><button type="button" disabled={action.busy} onClick={() => associate(process.pid)}>关联此进程</button>{' '}
            <button type="button" disabled={action.busy} onClick={() => terminate(process.pid)}>强制结束</button></td>
        </tr>)}</tbody>
      </table>
    </CatalogViewport>}
    <div className="runtime-detail-actions">
      <button type="button" onClick={() => dialog.current?.close()}>关闭</button>
      <button type="button" disabled={processes.loading || action.busy} onClick={processes.retry}>重新扫描</button>
    </div>
  </dialog>
}
