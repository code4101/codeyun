import React from 'react'
import type { FanxiuGameStateInspectionStatus, FanxiuInfoWindowControlStatus, FanxiuInfoWindowSettings } from '@/api/fanxiu/scheduler'
import './schedulerRuntimeStatus.css'

type Setting = keyof FanxiuInfoWindowSettings
const options: { key: Setting; label: string; help?: string; requires?: Setting; blockedBy?: Setting }[] = [
  { key: 'show_adb_frame', label: 'ADB 游戏画面覆盖', help: '覆盖模拟器的 Android 显示区域，超过 1 秒补帧；跟随模拟器隐藏和最小化' },
  { key: 'adb_mouse_control', label: '画面鼠标传递', help: '点击和拖拽按实际 ADB 帧尺寸换算；松开鼠标后发送一次', requires: 'show_adb_frame' },
  { key: 'auto_fit_window', label: '窗口适应屏幕', help: '按显示器可用区域调整桌面窗口，保留 Android 逻辑分辨率' },
  { key: 'auto_refresh', label: '10 秒无更新自动识别', help: '场景快照超过 10 秒未更新且 Kernel 空闲时识别一次，关闭网页后仍有效' },
  { key: 'show_scene_id', label: '场景编号' },
  { key: 'show_scene_score', label: '识别置信度' },
  { key: 'show_magic_crystal', label: '累计魔晶', help: '魔道入侵自动除魔中显示 Runtime 活动累计魔晶及读取延迟' },
  { key: 'show_xutian_currency', label: '累计纳元晶', help: '虚天殿自动挑战中显示只读 Runtime 钱包中的累计纳元晶' },
  { key: 'show_scene_identity_shapes', label: '场景标识框', help: '显示当前场景中标记为 isSceneIdentity 的 Shape', blockedBy: 'show_all_shapes' },
  { key: 'show_all_shapes', label: '全部 Shape', help: '显示当前场景中的全部非分组 Shape，包含场景标识框' },
]

function Inspection({ inspection }: { inspection: FanxiuGameStateInspectionStatus | null }) {
  const status = inspection?.status
  const isError = status === 'error' || status === 'unavailable'
  const statusText = !inspection ? '等待读取' : status === 'paused' ? '已暂停' : status === 'starting' ? '启动中'
    : isError ? '异常' : inspection.probe_count ? '运行中' : '运行中，暂无巡检项'
  const statusClass = isError ? 'is-error' : status === 'paused' || !inspection ? 'is-paused' : 'is-running'
  const seconds = Number(inspection?.interval_seconds || 60)
  const interval = seconds % 60 === 0 ? `每 ${seconds / 60} 分钟` : `每 ${seconds} 秒`
  const probes = inspection?.probes?.map(probe => String(probe.label || probe.id || '').trim()).filter(Boolean).join('、') || '暂无'
  return <section className="scheduler-runtime-panel" data-testid="game-state-inspection-panel">
    <header className="scheduler-runtime-header">
      <div>
        <h3>{inspection?.name || '游戏状态巡检'}</h3>
        <p>{inspection?.description || '定期读取游戏状态，按业务事实提前相关作业'}</p>
      </div>
      <span className={`scheduler-runtime-badge ${statusClass}`}>{statusText}</span>
    </header>
    <div className="inspection-facts">
      <span>周期 <strong>{interval}</strong></span><span>巡检项 <strong>{probes}</strong></span>
      <span>最近检查 <strong>{inspection?.last_checked_at || '-'}</strong></span>
      <span>结果 <strong>{inspection?.last_message || '-'}</strong></span>
    </div>
  </section>
}

export interface SchedulerRuntimeStatusProps {
  inspection: FanxiuGameStateInspectionStatus | null
  renderer: FanxiuInfoWindowControlStatus['renderer'] | undefined
  settings: FanxiuInfoWindowSettings
  ready: boolean
  saving: boolean
  setSetting: (key: Setting, value: boolean) => void
}

export function SchedulerRuntimeStatus({ inspection, renderer, settings, ready, saving, setSetting }: SchedulerRuntimeStatusProps) {
  const status = !ready ? '等待读取' : !settings.enabled ? '已关闭' : renderer?.visible ? '显示中' : renderer?.running ? '等待 MuMu' : '启动中'
  const stateClass = !settings.enabled ? 'is-paused' : renderer?.visible ? 'is-running' : ''
  return <div className="scheduler-runtime-panels">
    <Inspection inspection={inspection} />
    <section className="scheduler-runtime-panel" data-testid="fanxiu-info-window-panel">
      <header className="scheduler-runtime-header">
        <div className="info-window-heading"><h3>凡修信息窗</h3><span className={`scheduler-runtime-badge ${stateClass}`}>{status}</span></div>
        <input className="scheduler-runtime-switch" type="checkbox" role="switch" aria-label="开关凡修信息窗"
          checked={settings.enabled} disabled={!ready || saving} onChange={event => setSetting('enabled', event.currentTarget.checked)} />
      </header>
      <div className="info-window-options">
        {options.map(({ key, label, help, requires, blockedBy }) => <label key={key} title={help}>
          <span>{label}</span><input className="scheduler-runtime-switch" type="checkbox" role="switch" checked={settings[key]}
            disabled={!ready || saving || !settings.enabled || Boolean(requires && !settings[requires]) || Boolean(blockedBy && settings[blockedBy])}
            onChange={event => setSetting(key, event.currentTarget.checked)} />
        </label>)}
      </div>
    </section>
  </div>
}
