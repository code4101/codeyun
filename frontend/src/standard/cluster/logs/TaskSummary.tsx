import React, { useEffect, useState } from 'react'
import { formatBytes, formatDuration, formatTime, timestampSeconds, type RuntimeTask } from './runtimeDetail'

function RunDuration({ startedAt }: { startedAt: number }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(timer)
  }, [])
  return <>时长 {formatDuration(Math.max(0, Math.floor(now / 1000 - startedAt)))}</>
}

export function TaskSummary({ task, deviceName, builtin }: { task: RuntimeTask; deviceName: string; builtin: boolean }) {
  const status = task.status
  const start = timestampSeconds(status.started_at)
  return <dl className="runtime-task-summary">
    <div><dt>名称</dt><dd>{task.name}</dd></div>
    <div><dt>设备</dt><dd>{deviceName || task.device_id || 'Local'}</dd></div>
    <div><dt>状态</dt><dd>{status.running ? '运行' : '停止'}{status.pid ? ` · PID ${status.pid}` : ''}</dd></div>
    <div><dt>{builtin ? '阶段' : '资源使用'}</dt><dd>{builtin ? status.message || '-'
      : status.running ? `CPU: ${status.cpu_percent ?? '-'}% · Mem: ${formatBytes(status.memory_rss)}` : '-'}</dd></div>
    <div><dt>启动时间</dt><dd>{formatTime(status.started_at)}</dd></div>
    <div><dt>结束/时长</dt><dd>{status.running && start ? <RunDuration key={start} startedAt={start} />
      : status.finished_at ? `结束 ${formatTime(status.finished_at)}` : '-'}</dd></div>
    <div><dt>定时调度</dt><dd>{task.schedule_label || task.schedule || '手动'}</dd></div>
    <div><dt>超时时间</dt><dd>{formatDuration(task.timeout)}</dd></div>
    <div className="runtime-summary-wide"><dt>执行</dt><dd>{task.command || task.description || '-'}</dd></div>
    {!builtin && <div className="runtime-summary-wide"><dt>工作目录</dt><dd>{task.cwd || '默认'}</dd></div>}
    {!builtin && task.description && <div className="runtime-summary-wide"><dt>描述</dt><dd>{task.description}</dd></div>}
  </dl>
}
