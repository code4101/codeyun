import React, { useId, useLayoutEffect, useRef, type ReactNode } from 'react'
import type { RuntimeViewProps } from './RuntimeOperationsView'
import type { RuntimeOperationsView } from './runtimeOperationsController'

type TaskForm = RuntimeOperationsView['taskForm']

function Dialog({ title, width, children, footer, close, feedback }: {
  title: string
  width: number
  children: ReactNode
  footer?: ReactNode
  close: () => void
  feedback?: RuntimeOperationsView['feedback']
}) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => { ref.current?.showModal() }, [])
  return <dialog ref={ref} className="runtime-dialog" style={{ width }} aria-labelledby={id}
    onCancel={event => { event.preventDefault(); close() }}
    onClick={event => { if (event.target === event.currentTarget) close() }}>
    <div className="runtime-dialog-panel">
      <header className="runtime-dialog-header">
        <h2 id={id}>{title}</h2>
        <button className="runtime-button runtime-link" type="button" aria-label="关闭" onClick={close}>×</button>
      </header>
      {children}
      {footer && <footer className="runtime-dialog-footer">{footer}</footer>}
      {feedback && <div className={`runtime-toast ${feedback.type}`}
        role={feedback.type === 'error' ? 'alert' : 'status'}>{feedback.text}</div>}
    </div>
  </dialog>
}

function Action({ children, onClick, kind = '', disabled }: {
  children: ReactNode
  onClick: () => void
  kind?: string
  disabled?: boolean
}) {
  return <button type="button" className={`runtime-button ${kind}`} onClick={onClick} disabled={disabled}>{children}</button>
}

function Field({ label, required, children }: { label: string; required?: boolean; children: ReactNode }) {
  return <div className="runtime-field">
    <span className="runtime-field-label">{required && <span aria-hidden="true">*</span>}{label}</span>
    <div className="runtime-field-content">{children}</div>
  </div>
}

const modes = [['manual', '手动'], ['once', '一次'], ['interval', '间隔'], ['daily', '每天'],
  ['weekly', '每周'], ['monthly', '每月'], ['cron', 'Cron']] as const
const weekdays = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const normalizeDateField = (text: string) => text.length === 16 ? `${text}:00` : text

function dateDisplay(value: string) {
  if (!value) return ''
  if (/T\d\d:\d\d(?::\d\d)?$/.test(value)) return value
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  const pad = (part: number) => String(part).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function DateField({ label, value, change }: { label: string; value: string; change: (text: string) => void }) {
  return <input className="runtime-input schedule-once" type="datetime-local" step="1"
    aria-label={label} value={dateDisplay(value)} onChange={event => change(normalizeDateField(event.currentTarget.value))} />
}

function ScheduleNumber({ label, value, max, change }: {
  label: string
  value: number
  max?: number
  change: (value: number) => void
}) {
  return <input className="runtime-input schedule-number" type="number" min={1} max={max} aria-label={label}
    value={value || ''} onChange={event => change(Number(event.currentTarget.value))}
    onBlur={event => {
      const number = event.currentTarget.valueAsNumber
      if (Number.isFinite(number)) change(Math.max(1, Math.min(max ?? Infinity, number)))
    }} />
}

function WeekdayInput({ selected, change }: { selected: number[]; change: (days: number[]) => void }) {
  const ref = useRef<HTMLDetailsElement>(null)
  useLayoutEffect(() => {
    const outside = (event: PointerEvent) => {
      const menu = ref.current
      if (menu?.open && !menu.contains(event.target as Node)) menu.open = false
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [])
  return <details ref={ref} className="runtime-weekdays" onBlur={event => {
    if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false
  }} onKeyDown={event => {
    if (event.key !== 'Escape' || !event.currentTarget.open) return
    event.preventDefault()
    event.currentTarget.open = false
    event.currentTarget.querySelector('summary')?.focus()
  }}>
    <summary className="runtime-input">{selected.map(day => weekdays[day - 1]).filter(Boolean).join('、') || '选择星期'}</summary>
    <div className="runtime-weekday-options">
      {weekdays.map((day, index) => <label key={day}><input type="checkbox" checked={selected.includes(index + 1)}
        onChange={event => change(event.currentTarget.checked
          ? [...selected, index + 1] : selected.filter(value => value !== index + 1))} />{day}</label>)}
    </div>
  </details>
}

function ScheduleFields({ form, change, builtin }: {
  form: TaskForm
  change: (patch: Partial<TaskForm>) => void
  builtin?: boolean
}) {
  const mode = form.schedule_mode
  const time = <input type="time" className="runtime-input schedule-time" aria-label="触发时间"
    value={form.schedule_time} onChange={event => change({ schedule_time: event.currentTarget.value })} />
  const service = form.runtime_kind === 'service'
  return <>
    <Field label="定时">
      <div className="schedule-editor">
        <select className="runtime-input schedule-mode-select" aria-label="定时模式" value={mode}
          onChange={event => change({ schedule_mode: event.currentTarget.value })}>
          {modes.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        {mode === 'once' && <DateField label="触发日期" value={form.schedule_once_at} change={schedule_once_at => change({ schedule_once_at })} />}
        {mode === 'interval' && <>
          <ScheduleNumber label="间隔数值" value={form.schedule_interval_value}
            change={schedule_interval_value => change({ schedule_interval_value })} />
          <select className="runtime-input schedule-unit-select" aria-label="间隔单位" value={form.schedule_interval_unit}
            onChange={event => change({ schedule_interval_unit: event.currentTarget.value })}>
            <option value="minutes">分钟</option><option value="hours">小时</option><option value="days">天</option>
          </select>
        </>}
        {mode === 'daily' && time}
        {mode === 'weekly' && <>
          <WeekdayInput selected={form.schedule_weekdays} change={schedule_weekdays => change({ schedule_weekdays })} />
          {time}
        </>}
        {mode === 'monthly' && <>
          <ScheduleNumber label="每月日期" max={31} value={form.schedule_month_day}
            change={schedule_month_day => change({ schedule_month_day })} />
          <span className="schedule-text">日</span>{time}
        </>}
        {mode === 'cron' && <input className="runtime-input schedule-cron" aria-label="Cron 表达式" placeholder="*/5 * * * *"
          value={form.schedule_cron} onChange={event => change({ schedule_cron: event.currentTarget.value })} />}
      </div>
    </Field>
    <Field label="下次触发">
      <DateField label="下次触发" value={form.next_run_at} change={next_run_at => change({ next_run_at })} />
    </Field>
    {mode !== 'manual' && <Field label={builtin ? '失败处理' : '触发动作'}>
      <div className="schedule-editor">
        {!builtin && <select className="runtime-input schedule-action-select" aria-label="触发动作"
          value={form.scheduled_action} onChange={event => change({ scheduled_action: event.currentTarget.value })}>
          <option value="default">{service ? '默认：重启' : '默认：排队执行'}</option>
          {service ? <>
            <option value="start">启动</option><option value="restart">重启</option>
            <option value="ensure_running">确保运行</option><option value="stop">停止</option>
          </> : <><option value="enqueue">排队执行</option><option value="start">直接启动</option></>}
        </select>}
        <label className="runtime-checkbox"><input type="checkbox" checked={form.retry_enabled}
          onChange={event => change({ retry_enabled: event.currentTarget.checked })} />{builtin ? '重试' : '失败重试'}</label>
        {form.retry_enabled && <>
          <ScheduleNumber label="重试间隔" value={form.retry_minutes} change={retry_minutes => change({ retry_minutes })} />
          <span className="schedule-text">分钟后</span>
        </>}
      </div>
    </Field>}
  </>
}

export function RuntimeOperationsDialogs({ view, controller }: RuntimeViewProps) {
  const { taskForm, deviceForm, saving, confirmation } = view
  const feedback = confirmation ? null : view.feedback
  return <>
    {view.jobDialog && <Dialog title="添加作业" width={640} close={controller.closeJobDialog} feedback={feedback}
      footer={<Action onClick={controller.closeJobDialog}>关闭</Action>}>
      <div className="job-catalog" aria-busy={view.loadingCatalog || undefined}>
        <div className="job-catalog-list">
          {view.jobCatalog.map(item => <div key={item.key} className="job-catalog-row">
            <div className="job-catalog-main">
              <div className="job-catalog-title"><strong>{item.title}</strong><span>{item.category}</span></div>
              <p title={item.description}>{item.description}</p><small>{item.schedule_label || '手动触发'}</small>
            </div>
            <Action kind="runtime-small" onClick={() => { void controller.handleAddBuiltinJobType(item) }}
              disabled={item.added || !!view.addingJob}>{item.added ? '已添加' : '添加'}</Action>
          </div>)}
        </div>
        {view.loadingCatalog ? <p role="status">正在读取作业类型…</p>
          : !view.jobCatalog.length && <p className="runtime-empty">暂无可添加作业类型</p>}
      </div>
    </Dialog>}
    {view.taskDialog && <Dialog title={`${view.editingTask ? '配置' : '新建'}${controller.runtimeKindLabel(taskForm.runtime_kind)}`}
      width={560} close={controller.closeTaskDialog} feedback={feedback} footer={<>
        <Action onClick={controller.closeTaskDialog}>取消</Action>
        <Action kind="runtime-primary" onClick={controller.handleSubmitTask} disabled={saving}>{view.editingTask ? '保存' : '创建'}</Action>
      </>}>
      <Field label="名称" required><input className="runtime-input" aria-label="名称" aria-required="true" placeholder="名称"
        value={taskForm.name} onChange={event => controller.patchTaskForm({ name: event.currentTarget.value })} /></Field>
      <Field label="设备"><input className="runtime-input" aria-label="设备" value={taskForm.device_id} disabled />
        <div className="form-tip">默认创建在当前选中的 CodeYun 实例上</div></Field>
      <Field label="命令" required><textarea className="runtime-input" aria-label="命令" aria-required="true" rows={2}
        placeholder="例如: python -m module.name args" value={taskForm.command}
        onChange={event => controller.patchTaskForm({ command: event.currentTarget.value })} /></Field>
      <Field label="工作目录"><input className="runtime-input" aria-label="工作目录" placeholder="可选: 执行目录绝对路径"
        value={taskForm.cwd} onChange={event => controller.patchTaskForm({ cwd: event.currentTarget.value })} /></Field>
      <Field label="描述"><input className="runtime-input" aria-label="描述" placeholder="可选: 任务描述" value={taskForm.description}
        onChange={event => controller.patchTaskForm({ description: event.currentTarget.value })} /></Field>
      <ScheduleFields form={taskForm} change={controller.patchTaskForm} />
      <Field label="超时时间"><input className="runtime-input" type="number" aria-label="超时时间" placeholder="单位: 秒" value={taskForm.timeout ?? ''}
        onChange={event => controller.patchTaskForm({ timeout: event.currentTarget.value === '' ? null : event.currentTarget.valueAsNumber })} />
        <div className="form-tip">命令运行超过指定秒数后自动停止。留空表示不限制。</div></Field>
      <details className="runtime-nlp">
        <summary>自然语言解析 (实验性)</summary>
        <div><input className="runtime-input" aria-label="定时规则描述" placeholder="例如: 每5分钟, 超时1小时" value={view.nlpInput}
          onChange={event => controller.setNlpInput(event.currentTarget.value)} />
          <Action onClick={controller.parseNlp}>解析</Action></div>
      </details>
    </Dialog>}
    {view.scheduleDialog && <Dialog title={`配置定时${view.scheduleTarget?.title ? ` · ${view.scheduleTarget.title}` : ''}`}
      width={560} close={controller.closeScheduleDialog} feedback={feedback} footer={<>
        <Action onClick={controller.closeScheduleDialog}>取消</Action>
        <Action kind="runtime-primary" onClick={controller.handleSubmitBuiltinSchedule} disabled={saving}>保存</Action>
      </>}>
      <ScheduleFields form={taskForm} change={controller.patchTaskForm} builtin />
    </Dialog>}
    {view.deviceDialog && <Dialog title="设备管理" width={600} close={controller.closeDeviceDialog} feedback={feedback}>
      <div className="runtime-device-list"><table aria-label="已关联设备">
        <thead><tr>{['名称', '模式', '设备ID', '地址', '操作'].map(column => <th scope="col" key={column}>{column}</th>)}</tr></thead>
        <tbody>{view.devices.map(device => <tr key={device.id}>
          <td>{device.name}</td><td>{device.mode === 'local' ? '本地' : '远程'}</td><td>{device.device_id}</td>
          <td>{device.mode === 'local' ? '平台后端本地直达' : device.server_url || '-'}</td>
          <td><Action kind="runtime-link runtime-small runtime-accent" onClick={() => controller.handleSwitchDevice(device)}>切换</Action>
            <Action kind="runtime-link runtime-small runtime-danger-text" onClick={() => { void controller.handleDeleteDevice(device) }}>移除</Action></td>
        </tr>)}</tbody>
      </table></div>
      <div className="runtime-divider">添加设备</div>
      <Field label="接入模式" required>
        <div className="runtime-mode" role="group" aria-label="接入模式">
          <button type="button" className="runtime-button" aria-pressed={deviceForm.mode === 'local'}
            onClick={() => controller.patchDeviceForm({ mode: 'local' })}>本地设备</button>
          <button type="button" className="runtime-button" aria-pressed={deviceForm.mode === 'remote'}
            onClick={() => controller.patchDeviceForm({ mode: 'remote' })}>远程设备</button>
        </div>
        <div className="form-tip">本地设备由平台后端直接执行；远程设备由平台后端使用这条入口资产去代理访问。</div>
      </Field>
      {deviceForm.mode === 'remote' && <Field label="后端地址" required>
        <input className="runtime-input" aria-label="后端地址" aria-required="true" placeholder="例如 http://192.168.1.5:8000"
          value={deviceForm.server_url} onChange={event => controller.patchDeviceForm({ server_url: event.currentTarget.value })} />
        <div className="form-tip">系统会用后端地址和 Token 自动读取目标设备身份；不允许填写 localhost、127.0.0.1、::1。</div>
      </Field>}
      <Field label="别名"><input className="runtime-input" aria-label="别名" placeholder="可选: 给设备起个名字" value={deviceForm.name}
        onChange={event => controller.patchDeviceForm({ name: event.currentTarget.value })} /></Field>
      <Field label="Token" required><textarea className="runtime-input" aria-label="Token" aria-required="true" rows={2}
        autoComplete="off" placeholder="请输入目标设备的 API Token" value={deviceForm.token}
        onChange={event => controller.patchDeviceForm({ token: event.currentTarget.value })} />
        <div className="form-tip">Token 属于用户自己的连接资产，填错会导致后续连接失败，但系统不会自动更正。</div>
      </Field>
      <Field label=""><Action kind="runtime-primary runtime-stretch" disabled={view.addingDevice} onClick={controller.handleAddDevice}>添加设备</Action></Field>
    </Dialog>}
    {view.tokenDialog && <Dialog title="更新访问令牌" width={400} close={controller.closeTokenDialog} feedback={feedback} footer={<>
      <Action onClick={controller.closeTokenDialog}>取消</Action>
      <Action kind="runtime-primary" onClick={controller.handleUpdateToken}>更新并重连</Action>
    </>}>
      <p className="runtime-token-warning">无法连接到设备。可能是 Token 已过期或网络不可达。请尝试更新 Token。</p>
      <Field label="Token"><textarea className="runtime-input" aria-label="Token" rows={3} autoComplete="off"
        placeholder="输入新的 API Token" value={view.tokenForm.token}
        onChange={event => controller.setNewToken(event.currentTarget.value)} /></Field>
    </Dialog>}
    {confirmation && <Dialog title={confirmation.title} width={420} close={() => controller.resolveConfirmation(false)} feedback={view.feedback} footer={<>
      <Action onClick={() => controller.resolveConfirmation(false)}>{confirmation.cancelButtonText}</Action>
      <Action kind="runtime-primary" onClick={() => controller.resolveConfirmation(true)}>{confirmation.confirmButtonText}</Action>
    </>}>
      <p className={`runtime-confirmation ${confirmation.type}`}>{confirmation.message}</p>
    </Dialog>}
  </>
}
