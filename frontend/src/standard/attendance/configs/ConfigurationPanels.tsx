import React, { useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { AttendanceAccount, AttendanceCourseDataStepRunnerConfig, AttendanceOrderLookupMode } from '@/api/attendance-configs'
import type { DeviceOption, FlowDraft, OrderDraft } from './configModel'
import styles from './configs.module.css'

function DeviceSelect({ label, value, items, placeholder, change }: {
  label: string; value: string; items: DeviceOption[]; placeholder: string; change: (next: string) => void
}) {
  return <select aria-label={label} value={value} onChange={event => change(event.target.value)}>
    <option value="">{placeholder}</option>
    {items.filter(item => item.selectable || item.id === value).map(item =>
      <option key={item.id} value={item.id} disabled={!item.selectable}>{item.label}</option>)}
  </select>
}

function ConfigForm({ label, busy, disabled, submit, children }: {
  label: string; busy: boolean; disabled: boolean; submit: () => void; children: ReactNode
}) {
  return <form className={styles.panel} onSubmit={event => { event.preventDefault(); submit() }}>
    <fieldset disabled={disabled} aria-busy={busy}>
      {children}
      <button className={styles.primary} type="submit">{busy ? '正在保存…' : label}</button>
    </fieldset>
  </form>
}

export function FlowPanel({ draft, runners, devices, busy, disabled, change, submit }: {
  draft: FlowDraft; runners: AttendanceCourseDataStepRunnerConfig[]; devices: DeviceOption[]
  busy: boolean; disabled: boolean; change: (draft: FlowDraft) => void; submit: () => void
}) {
  return <ConfigForm label="保存课程数据配置" busy={busy} disabled={disabled} submit={submit}>
    <header><h2>课程数据运行位置</h2><small>管理员共享</small></header>
    <label>课程数据浏览器设备
      <DeviceSelect label="课程数据浏览器设备" value={draft.browser} items={devices}
        placeholder="继承默认执行设备" change={browser => change({ ...draft, browser })} />
    </label>
    <label>课程数据主机
      <DeviceSelect label="课程数据主机" value={draft.host} items={devices}
        placeholder="当前 CodeYun 实例" change={host => change({ ...draft, host })} />
    </label>
    <section>
      <header><h3>课程数据单步覆盖</h3><small>{Object.values(draft.steps).filter(Boolean).length} 个覆盖</small></header>
      <div className={styles.stepList}>
        {runners.map(runner => {
          const id = String(runner.step)
          const title = runner.title.replace(/^step\d+\s*/, '')
          const defaultDevice = runner.default_role === 'browser_device' ? '课程数据浏览器' : '课程数据主机'
          const warning = draft.steps[id] === runner.configured_device_entry_id && (runner.device_missing || runner.device_inactive)
          return <div key={id} className={styles.stepRow} data-warning={warning || undefined}>
            <div><strong>step{id}</strong> <span>{title}</span>{warning && <small>当前设备不可用</small>}</div>
            <DeviceSelect label={`step${id} 运行设备`} value={draft.steps[id] ?? ''} items={devices}
              placeholder={`默认：${defaultDevice}`} change={value => change({ ...draft, steps: { ...draft.steps, [id]: value } })} />
          </div>
        })}
      </div>
    </section>
  </ConfigForm>
}

function PasswordField({ label, value, change, placeholder }: {
  label: string; value: string; change: (value: string) => void; placeholder?: string
}) {
  const [visible, setVisible] = useState(false)
  const id = useId()
  return <div className={styles.field}>
    <label htmlFor={id}>{label}</label>
    <div className={styles.password}>
      <input id={id} type={visible ? 'text' : 'password'} autoComplete="new-password" value={value}
        placeholder={placeholder} onChange={event => change(event.target.value)} />
      <button type="button" aria-label={`${visible ? '隐藏' : '显示'}${label}`} onClick={() => setVisible(current => !current)}>
        {visible ? '隐藏' : '显示'}
      </button>
    </div>
  </div>
}

export function OrderPanel({ draft, configured, devices, busy, disabled, change, submit }: {
  draft: OrderDraft; configured: boolean; devices: DeviceOption[]
  busy: boolean; disabled: boolean; change: (draft: OrderDraft) => void; submit: () => void
}) {
  return <ConfigForm label="保存采集与订单配置" busy={busy} disabled={disabled} submit={submit}>
    <header><h2>采集与订单默认配置</h2><small>管理员共享</small></header>
    <label>默认执行设备
      <DeviceSelect label="默认执行设备" value={draft.device} items={devices}
        placeholder="未指定设备" change={device => change({ ...draft, device })} />
    </label>
    <label>订单扫码提醒对象（每行一个，可留空）
      <textarea rows={4} value={draft.reminders} onChange={event => change({ ...draft, reminders: event.target.value })} />
    </label>
    <label>订单查单模式
      <select value={draft.lookup} onChange={event => change({ ...draft, lookup: event.target.value as AttendanceOrderLookupMode })}>
        <option value="browser_only">强制网页查最新数据</option>
        <option value="hybrid">数据库优先，查不到再网页</option>
        <option value="db_only">仅查看数据库缓存</option>
      </select>
    </label>
    <PasswordField label="操作密码" value={draft.password} placeholder="留空保留已保存密码"
      change={password => change({ ...draft, password, clearPassword: false })} />
    <div className={styles.actionRow}>
      <small>{draft.clearPassword ? '本次保存后清空' : configured ? '已配置' : '未配置'}</small>
      {configured && <button type="button" className={styles.danger} onClick={() =>
        change({ ...draft, password: '', clearPassword: !draft.clearPassword })}>
        {draft.clearPassword ? '取消清空' : '清空已保存密码'}
      </button>}
    </div>
  </ConfigForm>
}

export function AccountPanel({ account, disabled, edit, remove }: {
  account: AttendanceAccount | null; disabled: boolean; edit: () => void; remove: () => void
}) {
  return <section className={styles.panel}>
    <header><h2>问卷账号</h2>{!account && <button type="button" disabled={disabled} onClick={edit}>配置账号</button>}</header>
    {account ? <>
      <dl><dt>登录账号</dt><dd>{account.login_username}</dd><dt>登录密码</dt><dd>{account.password ? '••••••' : '未配置'}</dd></dl>
      <div className={styles.actionRow}>
        <button type="button" disabled={disabled} onClick={edit}>编辑账号</button>
        <button type="button" className={styles.danger} disabled={disabled} onClick={remove}>删除账号</button>
      </div>
    </> : <p>还没有配置问卷账号。</p>}
  </section>
}

export interface AccountDraft { id?: string; login_username: string; password: string }

export function AccountDialog({ action, busy, error, close, save, remove }: {
  action: { kind: 'edit'; account: AttendanceAccount | null } | { kind: 'delete'; account: AttendanceAccount }
  busy: boolean; error: string; close: () => void; save: (draft: AccountDraft) => void; remove: (id: string) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()
  const [draft, setDraft] = useState<AccountDraft>(() => action.kind === 'edit'
    ? { id: action.account?.id, login_username: action.account?.login_username ?? '', password: action.account?.password ?? '' }
    : { login_username: '', password: '' })
  const [validation, setValidation] = useState('')
  useLayoutEffect(() => { dialog.current?.showModal() }, [])
  const deleting = action.kind === 'delete'
  return <dialog ref={dialog} className={styles.dialog} aria-labelledby={id} onCancel={event => {
    event.preventDefault()
    if (!busy) close()
  }}>
    <form onSubmit={event => {
      event.preventDefault()
      if (action.kind === 'delete') { remove(action.account.id); return }
      if (!draft.login_username.trim() || !draft.password) {
        setValidation('请先填写登录账号和密码')
        return
      }
      setValidation('')
      save({ ...draft, login_username: draft.login_username.trim() })
    }}>
      <h2 id={id}>{deleting ? '删除问卷账号' : action.account ? '编辑问卷账号' : '配置问卷账号'}</h2>
      <fieldset disabled={busy}>
        {deleting ? <p>确定删除账号“{action.account?.name}”吗？</p> : <>
          <label>登录账号
            <input autoComplete="off" value={draft.login_username}
              onChange={event => setDraft({ ...draft, login_username: event.target.value })} />
          </label>
          <PasswordField label="登录密码" value={draft.password} change={password => setDraft({ ...draft, password })} />
        </>}
        {(validation || error) && <p className={styles.error} role="alert">{validation || error}</p>}
        <div className={styles.actionRow}>
          <button type="button" onClick={close}>取消</button>
          <button type="submit" className={deleting ? styles.danger : styles.primary}>{busy ? '处理中…' : deleting ? '确认删除' : '保存'}</button>
        </div>
      </fieldset>
    </form>
  </dialog>
}
