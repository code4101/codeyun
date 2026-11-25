import React, { useId, useMemo, useState, type CSSProperties } from 'react'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import { createRgbColor, fromHex, fromVbaValue, getColorDistance, getStandardColors, toHex, toPercentage, toVbaValue,
  type RgbColor } from '@/features/color-tools/colorToolkit'
import { colorCardStyle, secondaryColorName } from './colorWorkspace'

const channels = ['r', 'g', 'b'] as const
const vbaLimit = 256 ** 3

export function ColorValues({ hex, onChange, copy, reportError }: {
  hex: string; onChange: (hex: string) => void; copy: (text: string) => void; reportError: (message: string) => void
}) {
  const rgb = useMemo(() => fromHex(hex), [hex])
  function setChannel(channel: typeof channels[number], value: number) {
    const next = { ...rgb, [channel]: value }
    onChange(toHex(createRgbColor(next.r, next.g, next.b)))
  }

  function commitVba(draft: string, negative: boolean) {
    if (!/^-?\d+$/.test(draft.trim())) throw new Error('VBA 值需填写整数')
    const value = Number(draft)
    if (negative ? value < -vbaLimit || value >= 0 : value < 0 || value >= vbaLimit) {
      throw new Error(negative ? `VBA 负值范围应为 ${-vbaLimit} 到 -1` : `VBA 正值范围应为 0 到 ${vbaLimit - 1}`)
    }
    onChange(toHex(fromVbaValue(value)))
  }

  return <div className="top-grid">
    <section className="panel-card" aria-label="挑选颜色">
      <header className="panel-header"><h2>挑选颜色</h2><button type="button" onClick={() => copy(hex)}>复制 HEX</button></header>
      <div className="panel-body editor-grid">
        <div className="editor-preview" style={colorCardStyle(hex, rgb)}>
          <div className="editor-picker-row">
            <StandardColorPicker label="打开标准选色器" className="editor-picker-trigger" style={{ '--picker-color': hex } as CSSProperties}
              value={hex} onChange={onChange}>
              <span className="editor-picker-trigger__swatch" /><span className="editor-picker-trigger__label">标准选色</span>
              <span className="editor-picker-trigger__caret" />
            </StandardColorPicker>
          </div>
        </div>
        <div className="editor-form">
          <ColorField label="HEX" key={`hex-${hex}`} value={hex} commit={draft => onChange(toHex(fromHex(draft)))} reportError={reportError} />
          {channels.map(channel => <div className="form-row" key={channel}>
            <span>{channel.toUpperCase()}</span><div className="channel-row">
              <input type="range" aria-label={`${channel.toUpperCase()} 滑块`} min={0} max={255} value={rgb[channel]}
                onChange={event => setChannel(channel, event.target.valueAsNumber)} />
              <input type="number" aria-label={channel.toUpperCase()} min={0} max={255} value={rgb[channel]}
                onChange={event => setChannel(channel, Number(event.target.value))} />
            </div>
          </div>)}
          <ColorField label="VBA 正值" key={`pos-${hex}`} value={String(toVbaValue(rgb))} commit={draft => commitVba(draft, false)} reportError={reportError} />
          <ColorField label="VBA 负值" key={`neg-${hex}`} value={String(toVbaValue(rgb, true))} commit={draft => commitVba(draft, true)} reportError={reportError} />
          <div className="form-row"><span>百分比</span><output className="plain-value">{toPercentage(rgb).map(value => `${(value * 100).toFixed(2)}%`).join(' / ')}</output></div>
        </div>
      </div>
    </section>
    <SimilarColors hex={hex} rgb={rgb} copy={copy} />
  </div>
}

function ColorField({ label, value, commit, reportError }: {
  label: string; value: string; commit: (draft: string) => void; reportError: (message: string) => void
}) {
  const id = useId()
  const [draft, setDraft] = useState(value)
  const apply = () => {
    if (draft === value) return
    try { commit(draft) } catch (reason) { reportError(reason instanceof Error ? reason.message : '颜色格式错误') }
    setDraft(value)
  }
  return <div className="form-row"><label htmlFor={id}>{label}</label>
    <input id={id} value={draft} onChange={event => setDraft(event.target.value)} onBlur={apply}
      onKeyDown={event => { if (event.key === 'Enter') event.currentTarget.blur() }} /></div>
}

function SimilarColors({ hex, rgb, copy }: { hex: string; rgb: RgbColor; copy: (text: string) => void }) {
  const rows = useMemo(() => getStandardColors(2)
    .map(color => ({ color, distance: color.hex === hex ? 0 : getColorDistance(rgb, color, 'cie76') }))
    .sort((left, right) => left.distance - right.distance || left.color.displayName.length - right.color.displayName.length
      || left.color.hex.localeCompare(right.color.hex)).slice(0, 5), [hex, rgb])

  return <section className="panel-card" aria-label="相近标准色">
    <header className="panel-header"><h2>相近标准色</h2></header>
    <div className="panel-body similarity-list">{rows.map(({ color, distance }, index) =>
      <div className="similarity-card compact" key={color.hex} style={colorCardStyle(color.hex, color)}>
        <div className="similarity-row-main"><span className="similarity-rank">{index + 1}.</span>
          <span className="similarity-name">{color.displayName}</span>
          {secondaryColorName(color) && <span className="similarity-en">{secondaryColorName(color)}</span>}
          <span className="similarity-distance">距离 {distance.toFixed(2)}</span>
        </div>
        <button type="button" className="similarity-copy-btn" onClick={() => copy(color.hex)}>复制 {color.hex}</button>
      </div>)}</div>
  </section>
}
