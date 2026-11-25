import React, { useState } from 'react'
import { parseScheduleText, type RuntimeTask, type TaskFields } from './runtimeDetail'

export function TaskForm({ task, busy, save, cancel }: {
  task: RuntimeTask; busy: boolean; save: (draft: TaskFields) => void; cancel: () => void
}) {
  const [draft, setDraft] = useState<TaskFields>(() => ({
    name: task.name, command: task.command, cwd: task.cwd || '', description: task.description || '',
    device_id: task.device_id || '', schedule: task.schedule || '', timeout: task.timeout ?? null,
  }))
  const [hint, setHint] = useState('')
  const [text, setText] = useState('')
  function update(key: keyof TaskFields, value: string | number | null) {
    setDraft(previous => ({ ...previous, [key]: value }))
  }

  return <form className="runtime-edit-form" onSubmit={event => { event.preventDefault(); save(draft) }}>
    <div className="runtime-edit-row">
      <label>名称<input required value={draft.name} onChange={event => update('name', event.currentTarget.value)} /></label>
      <label>超时时间（秒）<input type="number" min="0" value={draft.timeout ?? ''}
        onChange={event => update('timeout', event.currentTarget.value ? event.currentTarget.valueAsNumber : null)} /></label>
    </div>
    <label>定时调度<input value={draft.schedule} placeholder="Cron 表达式（例如 */5 * * * *）"
      onChange={event => update('schedule', event.currentTarget.value)} /></label>
    <details>
      <summary>自然语言解析</summary>
      <div className="runtime-detail-actions">
        <input aria-label="自然语言调度" placeholder="例如每5分钟、超时1小时" value={text} onChange={event => setText(event.currentTarget.value)} />
        <button type="button" onClick={() => {
          const parsed = parseScheduleText(text)
          if (parsed) setDraft(previous => ({ ...previous, ...parsed }))
          setHint(parsed ? '已解析' : '无法解析，请手动填写 Cron 或超时秒数')
        }}>解析</button>
      </div>
      {hint && <small role="status">{hint}</small>}
    </details>
    <label>命令<textarea required rows={3} value={draft.command} onChange={event => update('command', event.currentTarget.value)} /></label>
    <label>工作目录<input value={draft.cwd} onChange={event => update('cwd', event.currentTarget.value)} /></label>
    <label>描述<input value={draft.description} onChange={event => update('description', event.currentTarget.value)} /></label>
    <div className="runtime-detail-actions">
      <button type="button" disabled={busy} onClick={cancel}>取消</button>
      <button type="submit" disabled={busy}>保存修改</button>
    </div>
  </form>
}
