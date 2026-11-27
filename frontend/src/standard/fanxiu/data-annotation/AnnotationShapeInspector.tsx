import React, { useEffect, useId, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import type { ShapeInspectorSurface, ShapeMatchRole } from './shapeInspector'
import './annotationShapeInspector.css'

const directions = [['none', '无'], ['up', '↑'], ['down', '↓'], ['left', '←'], ['right', '→']] as const
const ocrModes = [['contains', '包含'], ['exact', '等于'], ['wildcard', '通配符'], ['regex', '正则']] as const
const maskModes = [['inherit-envelope', '继承区域'], ['custom', 'OCR专用'], ['off', '不用抠图'], ['raw-alpha', '原始抠图']] as const

function sizeDescription(element: HTMLTextAreaElement) {
  element.style.height = 'auto'
  element.style.height = `${element.scrollHeight}px`
}

function ShapeText({ value, commit, placeholder, onBlur, className = '', multiline = false }: {
  value: string; commit: (value: string) => void; placeholder: string
  onBlur?: () => void; className?: string; multiline?: boolean
}) {
  const composing = useRef(false)
  const area = useRef<HTMLTextAreaElement>(null)
  const [composition, setComposition] = useState<string | null>(null)
  const displayed = composition ?? value
  useLayoutEffect(() => {
    if (area.current) sizeDescription(area.current)
  }, [displayed, multiline])
  useEffect(() => {
    const element = area.current
    if (!element) return
    let width = element.clientWidth
    const observer = new ResizeObserver(() => {
      if (element.clientWidth === width) return
      width = element.clientWidth
      sizeDescription(element)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [multiline])
  const events = {
    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (composing.current) setComposition(event.currentTarget.value)
      else commit(event.currentTarget.value)
    },
    onCompositionStart: () => { composing.current = true },
    onCompositionEnd: (event: React.CompositionEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      composing.current = false
      setComposition(null)
      commit(event.currentTarget.value)
    },
  }
  return multiline
    ? <textarea ref={area} className="shape-inspector-description" rows={4} value={displayed} placeholder={placeholder} {...events} />
    : <input className={`shape-inspector-input ${className}`} value={displayed} placeholder={placeholder} onBlur={onBlur} {...events} />
}

function ShapeNumber({ label, value, min, max, className, commit }: {
  label: string; value: number | null; min: number; max: number; className: string; commit: (value: number | null) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const [draft, setDraft] = useState<string | null>(null)
  useEffect(() => {
    const element = input.current
    if (!element) return
    const preserveValue = (event: WheelEvent) => {
      if (element.ownerDocument.activeElement === element) event.preventDefault()
    }
    element.addEventListener('wheel', preserveValue, { passive: false })
    return () => element.removeEventListener('wheel', preserveValue)
  }, [])
  return <input ref={input} className={`shape-inspector-input shape-inspector-number ${className}`} type="number" aria-label={label}
    min={min} max={max} step={1} value={draft ?? value ?? ''} onChange={event => {
      const { valueAsNumber, value: text } = event.currentTarget
      setDraft(text)
      commit(Number.isFinite(valueAsNumber) ? Math.min(max, Math.max(min, valueAsNumber)) : null)
    }} onBlur={() => setDraft(null)} />
}

function ShapeSelect<T extends string>({ label, value, options, className, commit }: {
  label: string; value: T; options: readonly (readonly [T, string])[]; className: string; commit: (value: T) => void
}) {
  return <select className={`shape-inspector-select ${className}`} aria-label={label} value={value}
    onChange={event => commit(event.currentTarget.value as T)}>
    {options.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
  </select>
}

function ShapeCheck({ label, checked, commit, text }: {
  label: string; checked: boolean; commit: (checked: boolean) => void; text?: string
}) {
  return <label className="shape-inspector-check" title={label}>
    <input type="checkbox" aria-label={label} checked={checked} onChange={event => commit(event.currentTarget.checked)} />
    <span className="shape-inspector-check-mark" aria-hidden="true" />
    {text && <span>{text}</span>}
  </label>
}

const roleNames = { image: '图像', ocr: 'OCR', scene: '场景标识' }
const roleLabels = { off: '关', optional: '定', required: '必' }
const roleTitles = { off: '不要求', optional: '命中即定', required: '必须命中' }

function RoleButton({ kind, role, action }: {
  kind: keyof typeof roleNames; role: ShapeMatchRole; action: () => void
}) {
  const title = `${roleNames[kind]}：${roleTitles[role]}`
  return <button type="button" className={`shape-condition-toggle is-${role}`} title={title} aria-label={title} onClick={action}>
    {roleLabels[role]}
  </button>
}

function LoadOptions<T extends string>({ label, value, options, commit }: {
  label: string; value: T; options: readonly (readonly [T, string])[]; commit: (value: T) => void
}) {
  const id = useId()
  return <div className="shape-load-config-row">
    <span id={id}>{label}</span>
    <div role="radiogroup" aria-labelledby={id} className="shape-load-options">
      {options.map(([key, text]) => <label key={key}>
        <input type="radio" name={id} value={key} checked={value === key} onChange={() => commit(key)} />
        <span>{text}</span>
      </label>)}
    </div>
  </div>
}

function ShapeLoadSettings({ values, edit }: Pick<ShapeInspectorSurface, 'values' | 'edit'>) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)

  useLayoutEffect(() => {
    if (!open) return
    const anchor = trigger.current
    const popup = panel.current
    if (!anchor || !popup) return
    function position() {
      if (!anchor || !popup || !popup.matches(':popover-open')) return
      const bounds = anchor.getBoundingClientRect()
      if (!anchor.getClientRects().length || bounds.bottom < 0 || bounds.top > innerHeight) {
        popup.hidePopover()
        return
      }
      const above = bounds.top - 16
      const below = innerHeight - bounds.bottom - 16
      const upward = popup.scrollHeight > below && above > below
      popup.style.maxHeight = `${Math.max(0, upward ? above : below)}px`
      popup.style.left = `${Math.round(Math.max(8, Math.min(bounds.left, innerWidth - popup.offsetWidth - 8)))}px`
      popup.style.top = `${Math.round(upward ? bounds.top - popup.offsetHeight - 12 : bounds.bottom + 12)}px`
    }
    position()
    window.addEventListener('resize', position)
    window.addEventListener('scroll', position, true)
    return () => {
      window.removeEventListener('resize', position)
      window.removeEventListener('scroll', position, true)
    }
  }, [open])

  return <>
    <button ref={trigger} type="button" className="shape-load-config-label" popoverTarget={id}
      aria-expanded={open} aria-controls={id}>窗口加载方向</button>
    <div ref={panel} id={id} className="shape-load-popover" popover="auto" aria-label="窗口加载设置"
      onToggle={event => setOpen(event.newState === 'open')}>
      <div className="shape-load-config">
        <LoadOptions label="步进" value={values.loadMode} options={ [['continuous', '连续'], ['paged', '整页（卡片）']] }
          commit={loadMode => edit({ loadMode })} />
        <LoadOptions label="边界" value={values.loadBoundary} options={ [['bounded', '有限'], ['cyclic', '循环']] }
          commit={loadBoundary => edit({ loadBoundary })} />
        <LoadOptions label="初始位置" value={values.loadInitialPosition} options={ [['start', '起始端'], ['unknown', '未知']] }
          commit={loadInitialPosition => edit({ loadInitialPosition })} />
      </div>
    </div>
  </>
}

function ShapeButton({ children, action, disabled, primary }: {
  children: ReactNode; action: () => void; disabled?: boolean; primary?: boolean
}) {
  return <button type="button" className={`shape-inspector-button${primary ? ' is-primary' : ''}`}
    disabled={disabled} onClick={action}>{children}</button>
}

export default function AnnotationShapeInspector({ surface }: { surface: ShapeInspectorSurface }) {
  const { values, edit, roles, detection, showOcrMaskControls } = surface
  return <div className="shape-fields">
    <ShapeText placeholder="标题" value={values.title} commit={title => edit({ title })} />
    {!surface.group && <>
      <div className="shape-detect-row">
        <span className="shape-action-group">
          <RoleButton kind="scene" role={roles.scene} action={() => surface.cycleRole('scene')} />
          <span>场景标识</span>
        </span>
        <div className="shape-jump-field">
          <span>场景跳转</span>
          <button type="button" className="shape-inline-help" title="查看场景跳转说明" aria-label="查看场景跳转说明"
            onClick={surface.jumpHelp}>?</button>
          <ShapeText className="shape-scene-jump-input" placeholder="17(3),18,-1" value={values.sceneJumpTarget}
            commit={sceneJumpTarget => edit({ sceneJumpTarget })} onBlur={surface.normalizeJump} />
        </div>
        <div className="shape-jump-field">
          <ShapeLoadSettings values={values} edit={edit} />
          <ShapeSelect label="窗口加载方向" className="shape-direction-select" options={directions} value={values.loadDirection}
            commit={loadDirection => edit({ loadDirection })} />
        </div>
        <ShapeCheck label="浮动" text="浮动" checked={values.floating} commit={floating => edit({ floating })} />
        <ShapeCheck label="锁定" text="锁定" checked={values.locked} commit={locked => edit({ locked })} />
        <span className="shape-row-break" aria-hidden="true" />
        <div className="shape-jump-field">
          <RoleButton kind="image" role={roles.image} action={() => surface.cycleRole('image')} />
          <span>图像</span><span>像素容差</span>
          <ShapeNumber label="像素容差" className="shape-pixel-tolerance-input" min={0} max={255} value={values.pixelTolerance}
            commit={pixelTolerance => edit({ pixelTolerance })} />
        </div>
        {([
          ['抠图', 'maskEnabled', () => surface.openMask('image')],
          ['容差', 'toleranceEnabled', surface.openTolerance],
          ['区分', 'discriminatorEnabled', surface.openDiscriminator],
        ] as const).map(([label, key, open]) => <div className="shape-action-group" key={key}>
          <ShapeCheck label={`启用${label}`} checked={values[key]} commit={checked => edit({ [key]: checked })} />
          <ShapeButton action={open}>{label}</ShapeButton>
        </div>)}
        <div className="shape-action-group shape-jitter-config">
          <ShapeCheck label="启用抖动校正" text="抖动" checked={values.jitterEnabled} commit={jitterEnabled => edit({ jitterEnabled })} />
          {values.jitterEnabled && <ShapeNumber label="抖动半径" className="shape-jitter-radius-input" min={1} max={12}
            value={values.jitterRadius} commit={jitterRadius => edit({ jitterRadius })} />}
        </div>
        <span className="shape-row-break" aria-hidden="true" />
        <div className="shape-action-group">
          <RoleButton kind="ocr" role={roles.ocr} action={() => surface.cycleRole('ocr')} />
          <span>OCR</span>
          <ShapeText className="shape-ocr-text-input" placeholder="文本" value={values.ocrText} commit={ocrText => edit({ ocrText })} />
          <ShapeSelect label="OCR匹配方式" className="shape-ocr-mode-select" options={ocrModes} value={values.ocrMatchMode}
            commit={ocrMatchMode => edit({ ocrMatchMode })} />
          {showOcrMaskControls && <ShapeSelect label="OCR抠图策略" className="shape-ocr-mask-mode-select" options={maskModes}
            value={values.ocrMaskMode} commit={ocrMaskMode => edit({ ocrMaskMode })} />}
          {showOcrMaskControls && values.ocrMaskMode === 'custom' &&
            <ShapeButton action={() => surface.openMask('ocr')}>OCR抠图</ShapeButton>}
        </div>
      </div>
      <div className="shape-detect-row">
        <div className="shape-action-group">
          <ShapeButton action={surface.detect} disabled={!detection.available} primary={detection.active}>
            {detection.active ? (detection.stopping ? '停止中' : '停止') : '检测'}
          </ShapeButton>
          <ShapeCheck label="循环" text="循环" checked={detection.loop} commit={surface.setDetectionLoop} />
          {detection.result && <span className="shape-detect-result">{detection.result}</span>}
          {detection.hasDebug && <ShapeButton action={surface.openDebug}>调试</ShapeButton>}
        </div>
      </div>
    </>}
    <ShapeText placeholder="说明" multiline value={values.description} commit={description => edit({ description })} />
  </div>
}
