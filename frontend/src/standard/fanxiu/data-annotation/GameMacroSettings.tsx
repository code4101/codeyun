import React, { useState } from 'react'
import { AnnotationDialog } from './AnnotationDialog'
import type { GameMacroConfig } from './gameMacroConfig'
import './gameMacroSettings.css'

function MacroNumber({ label, value, min, max, step, change }: {
  label: string
  value: number
  min: number
  max: number
  step: number
  change: (value: number) => void
}) {
  const [draft, setDraft] = useState<string | null>(null)
  return <label className="game-macro-config-row">
    <span>{label}</span>
    <input type="number" value={draft ?? value} min={min} max={max} step={step}
      onChange={event => {
        const input = event.currentTarget
        setDraft(input.value)
        if (!input.validity.badInput) change(Number(input.value))
      }}
      onBlur={() => setDraft(null)}
      onKeyDown={event => {
        if (event.key === 'Enter') event.currentTarget.blur()
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        event.preventDefault()
        setDraft(null)
        change(event.key === 'ArrowUp' ? value + step : value - step)
      }} />
  </label>
}

export default function GameMacroSettings({ config, update, close }: {
  config: GameMacroConfig
  update: (patch: Partial<GameMacroConfig>) => void
  close: () => void
}) {
  return <AnnotationDialog title="录制宏配置" width={420} close={close}>
    <div className="game-macro-config">
      <MacroNumber label="默认尺寸" value={config.defaultShapeSize} min={8} max={240} step={2}
        change={defaultShapeSize => update({ defaultShapeSize })} />
      <label className="game-macro-config-row">
        <span>拖拽耗时模式</span>
        <select value={config.dragDurationMode} onChange={event => update({
          dragDurationMode: event.target.value === 'fixed' ? 'fixed' : 'real',
        })}>
          <option value="real">真实耗时</option>
          <option value="fixed">固定耗时</option>
        </select>
      </label>
      {config.dragDurationMode === 'fixed' && <MacroNumber label="固定耗时 ms" value={config.defaultDragDurationMs}
        min={50} max={3000} step={50} change={defaultDragDurationMs => update({ defaultDragDurationMs })} />}
      <label className="game-macro-config-row">
        <span>标注模式</span>
        <select value={config.annotationMode} onChange={event => update({
          annotationMode: event.target.value === 'ai' ? 'ai' : 'simple',
        })}>
          <option value="simple">工程保底</option>
          <option value="ai">AI辅助</option>
        </select>
      </label>
    </div>
  </AnnotationDialog>
}
