import React, { useEffect, useState } from 'react'
import type { Device } from '@/api/deviceEntries'
import type { AnnotationControls, AnnotationMode, AnnotationRotation } from './annotationControls'

const modes: Array<[AnnotationMode, string]> = [['off', '关闭'], ['live', '直播'], ['control', '交互']]
const rotations: AnnotationRotation[] = ['0', '90', '180', '270']

function CaptureNumber({ label, value, min, max, step = 1, commit }: {
  label: string; value: number; min: number; max: number; step?: number; commit: (value: number) => void
}) {
  const [draft, setDraft] = useState(String(value))
  useEffect(() => setDraft(String(value)), [value])
  function apply() {
    const input = Number(draft)
    const next = draft && Number.isFinite(input) ? Math.min(max, Math.max(min, Math.round(input))) : value
    setDraft(String(next))
    if (next !== value) commit(next)
  }
  return <label>{label}<input type="number" value={draft} min={min} max={max} step={step}
    onChange={event => setDraft(event.target.value)} onBlur={apply} onKeyDown={event => {
      if (event.key === 'Enter') event.currentTarget.blur()
    }} /></label>
}

export function AnnotationToolbar({ devices, entryId, choose, controls, openScheduler, openMacroSettings }: {
  devices: Device[]; entryId: string; choose: (id: string) => void; controls: AnnotationControls | null
  openScheduler: () => void
  openMacroSettings?: () => void
}) {
  return <header className="annotation-toolbar">
    <h1>数据标注</h1>
    <div className="annotation-toolbar-row">
      <label>设备<select value={entryId} disabled={!devices.length} onChange={event => choose(event.target.value)}>
        {!devices.some(device => device.id === entryId) && <option value="">选择设备</option>}
        {devices.map(device => <option key={device.id} value={device.id}>{device.name}</option>)}
      </select></label>
      <span>MuMu模拟器 · ADB</span>
      <button type="button" onClick={openScheduler}>Kernel 调度器</button>
    </div>
    {controls && <>
      <div className="annotation-toolbar-row">
        <label title="直播只显示画面，交互可点击或拖拽，关闭停止取流">模式<select value={controls.mode}
          onChange={event => controls.setMode(event.target.value as AnnotationMode)}>
          {modes.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select></label>
        <span role="status" data-connected={controls.connected} data-connecting={controls.connecting}>{controls.status}</span>
        <button type="button" aria-pressed={controls.recording} onClick={controls.toggleRecording}>录制宏</button>
        <button type="button" onClick={openMacroSettings}>录制宏配置</button>
      </div>
      <div className="annotation-toolbar-row">
        <span>分辨率 {controls.resolution}</span>
        <label>画面裁边<input className="annotation-trim" placeholder="左,上,右,下" value={controls.trim}
          onChange={event => controls.setTrim(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter') controls.applyTrim()
          }} /></label>
        <label>旋转<select value={controls.rotation} onChange={event => controls.setRotation(event.target.value as AnnotationRotation)}>
          {rotations.map(value => <option value={value} key={value}>{value}°</option>)}
        </select></label>
        <CaptureNumber label="显示 (%)" value={controls.scale} min={20} max={500} step={5} commit={controls.setScale} />
        <CaptureNumber label="FPS" value={controls.fps} min={1} max={30} commit={controls.setFps} />
        <span>实际 {controls.actualFps}</span>
      </div>
    </>}
  </header>
}
