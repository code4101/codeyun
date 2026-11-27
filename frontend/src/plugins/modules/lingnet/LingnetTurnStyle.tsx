import React, { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { defaultTurnStyle, styleAxes, styleBand, turnModes, turnStylePrompt, type TurnStyle } from '@lingnet/chat/turnStyle'
import { useConversationPopover } from './useConversationPopover'
import './lingnetTurnStyle.css'

const scopeHelp = '每档对应具体行为要求，可展开查看实际随消息发送的文字。默认档不附加提示词。仅本次：消息保存成功后重置。本会话：在本浏览器保存并持续沿用，直至修改或恢复默认；不跨设备同步。偏好不改变工具权限。点击档位名称可单项复位。'
const modeHelp = '默认：按原始提问处理。分析探讨：先厘清目标与取舍，问题支持自由回答，暂不实施；自主程度此时只影响分析和方案选择，不触发实施。模式会按所选范围作用于每次发送。'

function Help({ text }: { text: string }) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLSpanElement>(null)
  const tip = useRef<HTMLSpanElement>(null)
  const timer = useRef<number>(undefined)
  const pinned = useRef(false)
  const [open, setOpen] = useState(false)
  useConversationPopover(open, anchor, surface, 'bottom-start', tip)
  const cancel = () => window.clearTimeout(timer.current)
  useEffect(() => cancel, [])
  const schedule = (visible: boolean) => {
    cancel()
    timer.current = window.setTimeout(() => setOpen(visible), visible ? 150 : 200)
  }
  return <span className="turn-style-help">
    <button type="button" ref={anchor} className="turn-style-help-mark" aria-label="说明"
      aria-describedby={open ? id : undefined}
      onPointerEnter={event => {
        if (event.pointerType === 'touch') return
        schedule(true)
      }}
      onPointerLeave={() => {
        cancel()
        if (!pinned.current) schedule(false)
      }}
      onClick={() => { cancel(); pinned.current = !pinned.current; setOpen(pinned.current) }}
      onBlur={() => { cancel(); pinned.current = false; setOpen(false) }}
      onKeyDown={event => {
        if (event.key !== 'Escape' || !open) return
        event.stopPropagation()
        cancel()
        pinned.current = false
        setOpen(false)
      }}>?</button>
    {open && createPortal(<span ref={surface} id={id} className="turn-style-floating turn-style-help-tip" role="tooltip"
      onPointerEnter={cancel} onPointerLeave={() => { if (!pinned.current) schedule(false) }}>
      {text}<span ref={tip} className="turn-style-arrow" aria-hidden="true" />
    </span>, document.body)}
  </span>
}

export default function LingnetTurnStyle({ value, scope, change, changeScope }: {
  value: TurnStyle
  scope: 'once' | 'conversation'
  change(value: TurnStyle): void
  changeScope(scope: 'once' | 'conversation'): void
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const tip = useRef<HTMLSpanElement>(null)
  const [open, setOpen] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const active = styleAxes.filter(axis => styleBand(value[axis.key]) !== 2).length + Number(value.mode === 'discuss')
  useConversationPopover(open, anchor, surface, 'top-start', tip)
  useEffect(() => {
    if (!open) return
    const dismiss = (event: PointerEvent) => {
      const target = event.target as Node
      if (!anchor.current?.contains(target) && !surface.current?.contains(target)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      setOpen(false)
      anchor.current?.focus()
    }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
    }
  }, [open])
  const setValue = (key: typeof styleAxes[number]['key'], next: number) => change({ ...value, [key]: next })

  return <>
    <button ref={anchor} type="button" className={`turn-style-trigger${active ? ' active' : ''}`}
      aria-expanded={open} aria-controls={open ? id : undefined}
      title="定制本次提问的模式与偏好" onClick={() => setOpen(!open)}>
      {value.mode === 'discuss' ? '探讨' : scope === 'conversation' ? '会话偏好' : '本次'}
      {!!active && <span> · {active}</span>}<span aria-hidden="true">⌃</span>
    </button>
    {open && createPortal(<div ref={surface} id={id} className="turn-style-floating turn-style-popover" role="dialog" aria-label="提问偏好">
      <div className="turn-style-panel">
        <header><strong>提问偏好</strong><Help text={scopeHelp} />
          <button type="button" className="reset-all" onClick={() => change(defaultTurnStyle())}>恢复默认</button></header>
        <fieldset className="turn-modes"><legend>范围</legend>
          <label><input type="radio" name={id + '-scope'} checked={scope === 'once'} onChange={() => changeScope('once')} />仅本次</label>
          <label><input type="radio" name={id + '-scope'} checked={scope === 'conversation'} onChange={() => changeScope('conversation')} />本会话</label>
        </fieldset>
        <fieldset className="turn-modes"><legend>模式</legend>
          {turnModes.map(mode => <label key={mode.value} title={mode.description}>
            <input type="radio" name={id + '-mode'} checked={(value.mode || 'default') === mode.value}
              onChange={() => change({ ...value, mode: mode.value })} />{mode.label}</label>)}
          <Help text={modeHelp} />
        </fieldset>
        {styleAxes.map(axis => {
          const label = axis.levels[styleBand(value[axis.key])]!.label
          const field = `${id}-${axis.key}`
          return <section className="style-axis" key={axis.key}>
            <div className="axis-title"><label htmlFor={field}>{axis.label}</label><Help text={axis.help} />
              <span className="axis-directions"><span>{axis.low}</span><span className="direction-arrows" aria-hidden="true">← · →</span><span>{axis.high}</span></span>
              <button className="value" type="button" aria-label={`${axis.label}恢复默认`} title="点击恢复默认"
                onClick={() => setValue(axis.key, .5)}>{label}</button>
            </div>
            <div className="axis-control"><div className="range"><i aria-hidden="true" />
              <input id={field} type="range" min="0" max="1" step="0.25" value={value[axis.key]}
                style={{ '--fill': `${value[axis.key] * 100}%` } as React.CSSProperties} aria-valuetext={label}
                onChange={event => setValue(axis.key, event.currentTarget.valueAsNumber)} />
            </div></div>
          </section>
        })}
        <details className="prompt-preview" open={previewOpen} onToggle={event => setPreviewOpen(event.currentTarget.open)}>
          <summary>查看附加提示词<span>{active ? `${active} 项定制` : '原样发送'}</span></summary>
          <pre>{turnStylePrompt(value) || '全部为默认值，将直接发送原始提问。'}</pre></details>
      </div>
      <span ref={tip} className="turn-style-arrow" aria-hidden="true" />
    </div>, document.body)}
  </>
}
