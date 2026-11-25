import React, { useEffect, useState, useSyncExternalStore } from 'react'
import api from '@/api'
import { errorMessage } from '@/api/httpErrors'
import { fetchDevices } from '@/api/deviceEntries'
import { stopRuntimeItem, triggerRuntimeItem, type RuntimeSource } from '@/api/runtime'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ServiceTokens } from '../services/ServiceTokens'
import '../services/services.css'
import { ProcessScanner } from './ProcessScanner'
import { RuntimeLogPane } from './RuntimeLogPane'
import { TaskForm } from './TaskForm'
import { TaskSummary } from './TaskSummary'
import type { TaskFields } from './runtimeDetail'
import { fetchRelatedProcesses, taskPath, useRuntimeDetail } from './useRuntimeDetail'
import './runtimeDetail.css'

function first(value: string | readonly (string | null)[] | null | undefined) {
  return typeof value === 'string' ? value : value?.[0]
}

export default function TaskLogs({ account, route, navigation }: ReactRouteServices) {
  const session = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return session.token ? <RuntimeEntry key={account.getGeneration()} route={route} navigation={navigation}
    isAdmin={Boolean(session.user?.is_superuser)} /> : null
}

function RuntimeEntry({ route, navigation, isAdmin }: Pick<ReactRouteServices, 'route' | 'navigation'> & { isAdmin: boolean }) {
  const taskId = first(route.params.id) || ''
  const entryId = first(route.query.entry_id) || first(route.query.device_id) || ''
  const source = route.query.source === 'builtin' ? 'builtin' : 'command'
  const devices = useCatalogResource(entryId ? fetchDevices : null)
  const device = devices.data?.find(candidate => candidate.id === entryId) ?? devices.data?.find(candidate => candidate.device_id === entryId)
  const canonical = device?.id
  useEffect(() => {
    if (!canonical || entryId === canonical) return
    const url = new URL(route.fullPath, window.location.origin)
    url.searchParams.delete('device_id')
    url.searchParams.set('entry_id', canonical)
    navigation.replace(url.pathname + url.search + url.hash)
  }, [canonical, entryId, route.fullPath, navigation])

  const unavailable = !entryId ? '缺少设备入口参数' : devices.data && !device ? '无法找到设备或无权访问' : devices.error
  const back = () => {
    const selected = canonical || entryId
    navigation.push(selected ? `/cluster/runtime?${new URLSearchParams({ entry_id: selected })}` : '/cluster/runtime')
  }
  return <article className="runtime-detail">
    <header><h1>运行详情</h1><button type="button" onClick={back}>返回列表</button></header>
    {devices.loading && <p role="status">正在读取设备</p>}
    {unavailable && <p role="alert">{unavailable} {devices.error && <button type="button" onClick={devices.retry}>重试</button>}</p>}
    {device && taskId && <RuntimeWorkspace key={`${device.id}:${source}:${taskId}`} entryId={device.id} deviceName={device.name}
      source={source} taskId={taskId} isAdmin={isAdmin} />}
  </article>
}

function RuntimeWorkspace({ entryId, deviceName, source, taskId, isAdmin }: {
  entryId: string; deviceName: string; source: RuntimeSource; taskId: string; isAdmin: boolean
}) {
  const detail = useRuntimeDetail(entryId, source, taskId)
  const action = useCatalogAction()
  const [editing, setEditing] = useState(false)
  const [scanning, setScanning] = useState(false)
  const [follow, setFollow] = useState(true)
  const [processNotice, setProcessNotice] = useState('')
  const { task } = detail
  const builtin = source === 'builtin'
  const service = builtin && task?.kind === 'service'
  const running = Boolean(task?.status.running)
  const activeJob = builtin && running && !service
  const ocr = builtin && taskId === 'ocr'
  const builtinAction = service && running ? 'stop' : 'trigger'
  const actionLabel = builtin ? (activeJob ? '运行中' : service
    ? task?.action_labels?.[builtinAction]?.trim() || (running ? '停止服务' : '启动服务') : '执行')
    : running ? '停止任务' : '启动任务'

  function runTask() {
    if (!task || activeJob) return
    setProcessNotice('')
    void action.run(async signal => {
      if (builtin) {
        const request = builtinAction === 'stop' ? stopRuntimeItem : triggerRuntimeItem
        try {
          await request(entryId, source, taskId, signal)
        } catch (error) {
          const message = task.action_error_messages?.[builtinAction]?.trim()
          if (message && !signal.aborted) throw new Error(`${message}（${errorMessage(error)}）`)
          throw error
        }
        signal.throwIfAborted()
        await detail.refresh()
        return task.action_success_messages?.[builtinAction]?.trim()
          || (service ? (running ? '服务已停止' : '服务已启动') : '作业已提交')
      }
      if (!running) {
        const matches = await fetchRelatedProcesses(entryId, taskId, signal).catch(() => [])
        signal.throwIfAborted()
        const exact = matches.filter(process => process.score >= 3)
        if (exact.length && !window.confirm(`已有 ${exact.length} 个完全匹配的进程（PID ${exact[0].pid}）。继续启动将产生新实例。`)) return
      }
      await api.post(taskPath(entryId, taskId, running ? '/stop' : '/start'), undefined, { signal })
      signal.throwIfAborted()
      await detail.refresh()
      return running ? `正在停止 ${task.name}` : `已启动 ${task.name}`
    })
  }

  function save(draft: TaskFields) {
    void action.run(async signal => {
      await api.post(taskPath(entryId, taskId, '/update'), draft, { signal })
      signal.throwIfAborted()
      setEditing(false)
      await detail.refresh()
      return '已保存任务配置'
    })
  }

  return <>
    <div className="runtime-detail-actions">
      {task && !builtin && !editing && <>
        <button type="button" disabled={action.busy} onClick={() => setEditing(true)}>编辑</button>
        <button type="button" disabled={action.busy} onClick={() => { setProcessNotice(''); setScanning(true) }}>同名进程</button>
      </>}
      <label><input type="checkbox" checked={follow} onChange={event => setFollow(event.currentTarget.checked)} /> 自动滚动</label>
      <button type="button" disabled={detail.loading} onClick={() => void detail.refresh()}>刷新</button>
      {task && !editing && <button type="button" className={running && !activeJob ? 'runtime-stop' : 'runtime-start'}
        disabled={action.busy || activeJob} onClick={runTask}>{actionLabel}</button>}
    </div>
    {detail.loading && !task && <p role="status">正在读取运行状态</p>}
    {(detail.error || action.error) && <p role="alert">{detail.error || action.error}</p>}
    {!detail.accessDenied && (processNotice || action.notice) && <p role="status">{processNotice || action.notice}</p>}
    {task && (editing ? <TaskForm task={task} busy={action.busy} save={save} cancel={() => { action.dismiss(); setEditing(false) }} />
      : <TaskSummary task={task} deviceName={deviceName} builtin={builtin} />)}
    {task && ocr && !editing && (isAdmin ? <ServiceTokens entryId={entryId} showTemplates={false} />
      : <section className="services-panel"><h2>Token</h2><p>管理员可管理</p></section>)}
    {!detail.accessDenied && <RuntimeLogPane lines={detail.logs} followBottom={follow} />}
    {task && scanning && <ProcessScanner entryId={entryId} taskId={taskId} close={() => setScanning(false)} onAssociated={pid => {
      setScanning(false)
      setProcessNotice(`已关联到进程 PID ${pid}`)
      void detail.refresh()
    }} />}
  </>
}
