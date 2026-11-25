import React, { useMemo } from 'react'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import { fromHex, mixWeightedColors, resolveMappedStandardColorInfo, toHex } from '@/features/color-tools/colorToolkit'
import { colorCardStyle, mixWeight, newMixColor, secondaryColorName, type MixColor } from './colorWorkspace'

interface Props {
  currentHex: string
  fill: string
  entries: MixColor[]
  onFill: (hex: string) => void
  onEntries: (update: (entries: MixColor[]) => MixColor[]) => void
  copy: (hex: string) => void
}

export function ColorMix({ currentHex, fill, entries, onFill, onEntries, copy }: Props) {
  const weight = entries.reduce((sum, entry) => sum + entry.weight, 0)
  const result = useMemo(() => toHex(mixWeightedColors(entries.map(row => ({ color: row.hex, weight: row.weight })),
    { fillColor: fill, fillToWeight: 100 }) ?? fromHex(fill)), [entries, fill])

  const edit = (id: number, change: Partial<Pick<MixColor, 'hex' | 'weight'>>) => {
    onEntries(current => current.map(color => color.id === id ? { ...color, ...change } : color))
  }

  return <section className="panel-card" aria-label="调色板">
    <header className="panel-header"><h2>调色板</h2></header>
    <div className="panel-body mix-composer">
      <div className="mix-section-head"><span className="mix-section-label">补全色</span><span className="mix-section-meta">自动补 {Math.max(0, 100 - weight)}</span></div>
      <div className="mix-fill-row"><div className="mix-single-row" style={colorCardStyle(fill)}>
        <MixSwatch hex={fill} label="选择补全色" onChange={onFill} />
        <button type="button" className="similarity-copy-btn mix-copy-btn" onClick={() => copy(fill)}>复制 {fill}</button>
      </div></div>
      <div className="mix-section-head"><span className="mix-section-label">搭配色</span><span className="mix-section-meta">当前总权重 {weight}</span></div>
      {entries.length > 0 ? <div className="selected-list">{entries.map((entry, index) => <div className="mix-selected-row" key={entry.id}>
        <MixSwatch hex={entry.hex} label={`选择搭配色 ${index + 1}`} onChange={hex => edit(entry.id, { hex })} />
        <button type="button" className="similarity-copy-btn mix-copy-btn" style={colorCardStyle(entry.hex)} onClick={() => copy(entry.hex)}>复制 {entry.hex}</button>
        <input type="number" aria-label={`权重 ${index + 1}`} className="weight-input" min={0} max={100} step={5} value={entry.weight}
          onChange={event => edit(entry.id, { weight: mixWeight(event.target.valueAsNumber) })} />
        <button type="button" className="mix-remove" aria-label={`移除搭配色 ${index + 1}`} onClick={() => onEntries(current => current.filter(row => row.id !== entry.id))}>×</button>
      </div>)}</div> : <div className="mix-empty">还没有搭配色。</div>}
      <div className="add-section"><button type="button" onClick={() => onEntries(current => [...current, newMixColor(currentHex)])}>新增颜色</button></div>
      <div className="mix-section-head"><span className="mix-section-label">混合映射结果</span></div>
      <div className="mix-result-row" style={colorCardStyle(result)}>
        <MixSwatch hex={result} label="混合结果" />
        <button type="button" className="similarity-copy-btn mix-copy-btn" onClick={() => copy(result)}>复制 {result}</button>
      </div>
    </div>
  </section>
}

function MixSwatch({ hex, label, onChange }: { hex: string; label: string; onChange?: (hex: string) => void }) {
  const mapped = useMemo(() => resolveMappedStandardColorInfo(hex, { range: 2, method: 'cie76' }).mappedColor, [hex])
  const alternate = secondaryColorName(mapped)
  const values = <span className="mix-color-trigger__main"><span className="mix-color-trigger__primary">{mapped.displayName}</span>
    {alternate && <span className="mix-color-trigger__secondary">{alternate}</span>}
    <span className="mix-color-trigger__meta">{hex}</span>
    {!onChange && mapped.hex !== hex && <span className="mix-color-trigger__meta">映射 {mapped.hex}</span>}
  </span>
  return onChange ? <StandardColorPicker className="mix-color-trigger" label={label} value={hex} onChange={onChange} style={colorCardStyle(hex)}>
    {values}<span className="mix-color-trigger__caret" />
  </StandardColorPicker> : <div className="mix-preview-card" aria-label={label} style={colorCardStyle(hex)}>{values}</div>
}
