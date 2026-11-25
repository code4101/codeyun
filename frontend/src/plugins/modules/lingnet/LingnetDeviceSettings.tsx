import React, { useEffect, useRef, useState } from 'react'
import type { NodeConfig, NodeView, Peer } from '@lingnet/deviceApi'
import { formatStamp } from '@lingnet/chat/time'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import { DevicePeers, DeviceStatus } from './LingnetDevicePeers'
import './lingnetDeviceSettings.css'

export type DeviceAction = (key: string, action: () => Promise<string | void>) => Promise<void>
type Settings = Partial<Omit<NodeConfig, 'node_id' | 'token' | 'enabled'>>
const permissionLabels: Record<string, string> = {
  bypassPermissions: '跳过所有审批（主体可直接办事）', acceptEdits: '自动接受编辑',
  default: '逐项审批（远程请求相当于只读）', plan: '只做计划',
}

export default function LingnetDeviceSettings({ api, signal, active }: {
  api: LingnetHostApi
  signal: AbortSignal
  active: boolean
}) {
  const [view, setView] = useState<NodeView>()
  const [peers, setPeers] = useState<Peer[]>([])
  const [draft, setDraft] = useState<Settings>({})
  const [attempt, retry] = useState(0)
  const [loadError, setLoadError] = useState('')
  const [notice, setNotice] = useState<{ message: string; bad: boolean }>()
  const [busy, setBusy] = useState('')
  const pending = useRef(false)

  useEffect(() => {
    let live = true
    setLoadError('')
    void Promise.all([api.getNode(), api.listPeers()]).then(([node, list]) => {
      if (!live || signal.aborted) return
      setView(node)
      setPeers(list)
    }).catch(error => { if (live && !signal.aborted) setLoadError(errorMessage(error)) })
    return () => { live = false }
  }, [api, signal, attempt])

  const run: DeviceAction = async (key, action) => {
    if (pending.current || signal.aborted) return
    pending.current = true
    setBusy(key)
    setNotice(undefined)
    try {
      const message = await action()
      if (message && !signal.aborted) setNotice({ message, bad: false })
    } catch (error) {
      if (!signal.aborted) setNotice({ message: errorMessage(error), bad: true })
    } finally {
      pending.current = false
      if (!signal.aborted) setBusy('')
    }
  }

  return <div className="lingnet-device-scroll">
    <div className="lingnet-device-settings">
      {loadError && <p role="alert">{loadError} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>}
      {notice && <p role={notice.bad ? 'alert' : 'status'}>{notice.message}</p>}
      {!view && !loadError && <p role="status">正在读取设备设置…</p>}
      {view && <>
        <LocalDevice api={api} signal={signal} view={view} active={active} draft={draft} busy={!!busy}
          setDraft={setDraft} setView={setView} run={run} />
        <DevicePeers api={api} signal={signal} active={active} peers={peers} setPeers={setPeers}
          busy={busy} run={run} problem={notice?.bad ? notice.message : ''}
          clearNotice={() => setNotice(undefined)} />
      </>}
    </div>
  </div>
}

function LocalDevice({ api, signal, view, active, draft, busy, setDraft, setView, run }: {
  api: LingnetHostApi
  signal: AbortSignal
  view: NodeView
  active: boolean
  draft: Settings
  busy: boolean
  setDraft: React.Dispatch<React.SetStateAction<Settings>>
  setView: (view: NodeView) => void
  run: DeviceAction
}) {
  const [showToken, setShowToken] = useState(false)
  const [showMore, setShowMore] = useState(false)
  const { config, endpoint, service, runtimes, runtime, roles } = view
  const form = { ...config, ...draft }
  const change = <K extends keyof Settings>(key: K, value: Settings[K]) =>
    setDraft(previous => ({ ...previous, [key]: value }))
  const dirty = Object.entries(draft).some(([key, value]) => config[key as keyof Settings] !== value)
  useEffect(() => { if (!active) setShowToken(false) }, [active])

  function enable(enabled: boolean) {
    if (enabled && config.permission_mode === 'bypassPermissions' && !window.confirm(
      '当前权限为“跳过所有审批”。持有本节点令牌的设备可以让本机 AI 直接读写文件、执行命令。确认开启接待？',
    )) return
    void run('enable', async () => { setView(await api.updateNode({ enabled })) })
  }

  const field = (key: 'display_name' | 'model' | 'cwd' | 'device_role' | 'inbox_dir', label: string, placeholder?: string) =>
    <label>{label}<input value={form[key]} placeholder={placeholder} onChange={event => change(key, event.target.value)} /></label>
  const paragraph = (key: 'local_context' | 'responsibilities' | 'role_notes', label: string, placeholder?: string) =>
    <label>{label}<textarea value={form[key]} rows={2} placeholder={placeholder} onChange={event => change(key, event.target.value)} /></label>

  return <section className="device-card" aria-label="本机">
    <header>
      <h3>本机</h3><DeviceStatus value={view.status} />
      <span className="device-muted">{view.display_name} · {view.platform.os} {view.platform.arch}</span>
      <label className="device-enable">
        <input type="checkbox" role="switch" checked={config.enabled} disabled={busy}
          onChange={event => enable(event.target.checked)} />接待其他设备
      </label>
    </header>
    <form onSubmit={event => {
      event.preventDefault()
      if (!dirty || busy) return
      void run('save', async () => {
        setView(await api.updateNode(draft))
        setDraft({})
        return '已保存'
      })
    }}>
      <fieldset disabled={busy}>
        <label>地址<input value={form.public_url} placeholder="本机的公网根地址"
          onChange={event => change('public_url', event.target.value)} /></label>
        {endpoint && <span className="device-muted">对方填 {endpoint}</span>}
        <div className="device-line"><span>令牌</span>
          <code aria-label="本机令牌">{active && showToken ? config.token : '•'.repeat(24)}</code>
          <button type="button" onClick={() => setShowToken(value => !value)}>{showToken ? '隐藏' : '显示'}</button>
          <button type="button" onClick={() => {
            if (!window.confirm('重新生成后旧令牌立即失效，已连接本机的设备需要重新导入本机配置。')) return
            void run('token', async () => {
              setView(await api.regenerateToken())
              return '已生成新令牌'
            })
          }}>重新生成</button>
        </div>
        {service && <div className="device-line"><span>服务</span>
          <span className="device-muted" title={`进程 ${service.pid}`}>启动于 {formatStamp(service.started_at * 1000)}</span>
          {service.restart_pending && <span className="device-muted">等待管理服务重启</span>}
          <button type="button" onClick={() => void run('restart', async () => {
            const info = await api.restartService()
            return info.running_turns || (!info.detached_chats && info.running_chats)
              ? '已请求重启，等待管理服务内的任务完成'
              : info.detached_chats ? '正在重启管理服务，会话继续运行' : '正在重启，稍后刷新'
          })}>{service.detached_chats ? '重启管理服务' : '空闲后重启'}</button>
        </div>}
        <div className="device-line">
          <label>AI <select value={form.runtime} onChange={event => change('runtime', event.target.value)}>
            {runtimes.map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
          </select></label>
          <span className="device-muted">{runtime.available ? runtime.executable : '本机未找到'}</span>
        </div>
        <button type="button" className="device-more" aria-expanded={showMore}
          onClick={() => setShowMore(value => !value)}>{showMore ? '⌄' : '›'} 更多设置</button>
        {showMore && <div className="device-advanced">
          <div className="device-grid">
            {field('display_name', '节点名称', view.display_name)}
            <label>角色<select value={form.role} onChange={event => change('role', event.target.value)}>
              {roles.map(role => <option key={role.id} value={role.id}>{role.label}</option>)}
            </select></label>
            <label>权限模式<select value={form.permission_mode} onChange={event => change('permission_mode', event.target.value)}>
              {runtime.permission_modes.map(mode => <option key={mode} value={mode}>{permissionLabels[mode] ?? mode}</option>)}
            </select></label>
            {field('model', '模型', '留空用默认模型')}
            {field('cwd', '工作目录')}
            <label>无输出判卡死（秒）<input type="number" min={60} max={7200} required value={Number.isFinite(form.timeout_seconds) ? form.timeout_seconds : ''}
              onChange={event => change('timeout_seconds', event.target.value === '' ? NaN : event.target.valueAsNumber)} /></label>
          </div>
          {field('device_role', '设备职责', '这台设备是做什么的')}
          {paragraph('local_context', '本机上下文', '仓库位置、数据目录、常驻服务等')}
          {paragraph('responsibilities', '负责事项')}
          {paragraph('role_notes', '角色补充')}
          {field('inbox_dir', '收件目录')}
          <div className="device-toggles">
            {([
              ['share_files', '文件共享', '允许已连接的设备凭本机令牌取文件'],
              ['remote_control', '远程操作', '允许已连接的设备移除本地文件到回收站或运行命令'],
              ['notify', '通知', '其他设备的任务完成或发来消息、文件时通知'],
            ] as const).map(([key, label, title]) => <label key={key} title={title}>
              <input type="checkbox" role="switch" checked={form[key]} onChange={event => change(key, event.target.checked)} />
              {label}
            </label>)}
          </div>
        </div>}
        {dirty && <button type="submit" className="device-primary" disabled={signal.aborted || !Number.isFinite(form.timeout_seconds)}>保存</button>}
      </fieldset>
    </form>
  </section>
}
