import React, { useLayoutEffect, useMemo, useState, type CSSProperties } from 'react'
import { resolveMappedStandardColor } from '@/features/color-tools/colorToolkit'
import { fromHex, getReadableTextColor } from '@/features/color-tools/colorToolkit'
import { selectorFieldStyle } from '../selectorPresentation'
import { isVirtualNoteCategory, normalizeNoteCategories } from '../noteSemantics'
import { getNodeTypeConfig, NOTE_CATEGORY_UNCATEGORIZED, normalizeNoteTypeWeight,
  resolveNoteTypesColor, type NodeTypeItem, type NoteTypeAssignment } from '../nodeConfig'
import { useNoteFieldPopover } from './useNoteFieldPopover'
import './notePropertyFields.css'
import './noteCategorySelector.css'

const uncategorized = NOTE_CATEGORY_UNCATEGORIZED
const categoryHelp = '分类用于业务归类并决定节点颜色；支持多分类，按各分类权重混色。'

export interface NoteCategorySelectorProps {
  value?: readonly NoteTypeAssignment[] | null
  categories: readonly NodeTypeItem[]
  label?: string
  showLabel?: boolean
  showHelpIcon?: boolean
  disabled?: boolean
  appearance?: 'node' | 'field' | 'inline'
  onOpen: () => void
  onChange: (value: NoteTypeAssignment[]) => void
  onHelp: () => void
  onManage: () => void
}

function swatch(color?: string): CSSProperties {
  return color ? { borderColor: color, color: getReadableTextColor(fromHex(color)), backgroundColor: color }
    : { borderColor: '#dcdfe6', color: '#606266', backgroundColor: '#fff' }
}

export function NoteCategorySelector({ value, categories, label = '分类', showLabel, showHelpIcon, disabled, appearance,
  onOpen, onChange, onHelp, onManage }: NoteCategorySelectorProps) {
  const { id, trigger, panel, content, open, setOpen, close } = useNoteFieldPopover(disabled)
  const [adding, setAdding] = useState(false)
  const assignments = normalizeNoteCategories(value)
  const sorted = [...assignments].sort((left, right) => right.weight - left.weight)
  const empty = assignments.every(item => item.key === uncategorized)
  const selected = new Set(assignments.map(item => item.key))
  const selectableCategories = categories.filter(item => item.id !== uncategorized && !isVirtualNoteCategory(item.id))
  const candidates = selectableCategories.filter(item => !selected.has(item.id))
  const color = assignments.some(item => item.key !== uncategorized && item.weight > 0)
    ? resolveNoteTypesColor(assignments, uncategorized) ?? '#FFFFFF' : undefined
  const mapped = useMemo(() => color && resolveMappedStandardColor(color, { range: 2, method: 'cie76' }), [color])
  const summary = sorted.map(({ key, weight }) => `${getNodeTypeConfig(key).label}${weight < 100 ? weight : ''}`).join(',') || '-'
  const tooltip = mapped ? `当前混色：${color}；最接近标准色：${mapped.displayName} · ${mapped.hex}` : '当前分类没有颜色'

  useLayoutEffect(() => {
    if (open) content.current?.querySelector<HTMLElement>('button:not(:disabled), select, input')?.focus({ preventScroll: true })
  }, [open, content])

  function commit(next: NoteTypeAssignment[]) {
    if (!disabled) onChange(normalizeNoteCategories(next))
  }

  return <div className="note-category-selector" data-appearance={appearance}>
    {showLabel && (showHelpIcon ? <button className="note-category-help note-property-label" type="button" title={categoryHelp}
      onClick={onHelp}>{label}:</button> : <span className="note-property-label" title={categoryHelp}>{label}:</span>)}
    <button ref={trigger} type="button" className="note-category-trigger" title={`${summary}\n${tooltip}`} disabled={disabled}
      style={selectorFieldStyle(swatch(color), appearance === 'field' || appearance === 'inline', appearance === 'inline')}
      aria-label={`${label}：${summary}`} aria-haspopup="dialog" aria-expanded={open} aria-controls={id} popoverTarget={id}>
      <span className="note-category-summary">{summary}</span>
      <span className="note-property-chevron" aria-hidden="true" />
    </button>
    <div id={id} ref={panel} popover="auto" role="dialog" aria-label={label} className="note-field-popover note-category-popover"
      onToggle={event => {
        const shown = event.newState === 'open'
        setOpen(shown)
        if (shown) onOpen()
        else setAdding(false)
      }}>
      <div ref={content} className="note-category-content">
        {(empty || adding) && (candidates.length ? <div className="note-category-options" role="group" aria-label="选择类别">
          {candidates.map(option => <button key={option.id} type="button" style={swatch(option.colorless ? undefined : option.baseColor)}
            onClick={() => {
              commit([...assignments, { key: option.id, weight: 100 }])
              setAdding(false)
              if (empty) close()
            }}>{option.label}</button>)}
        </div> : <p className="note-category-empty">暂无可选的锚点分类</p>)}
        {!empty && sorted.map(({ key, weight }) => {
          const category = getNodeTypeConfig(key)
          return <div key={key} className="note-category-row">
            <select value={key} aria-label={`${category.label}的分类`} style={swatch(category.colorless ? undefined : category.baseColor)}
              onChange={event => {
                const next = event.currentTarget.value
                if (!selected.has(next)) commit(assignments.map(item => item.key === key ? { ...item, key: next } : item))
              }}>
              {!selectableCategories.some(item => item.id === key) && <option value={key} disabled>{category.label}</option>}
              {selectableCategories.filter(item => item.id === key || !selected.has(item.id)).map(item => <option key={item.id} value={item.id}>{item.label}</option>)}
            </select>
            <input key={`${key}:${weight}`} type="number" min={0} max={100} step={5} defaultValue={weight}
              disabled={isVirtualNoteCategory(key)} aria-label={`${category.label}的权重`}
              onBlur={event => {
                const next = normalizeNoteTypeWeight(event.currentTarget.valueAsNumber)
                event.currentTarget.value = String(next)
                if (next !== weight) commit(assignments.map(item => item.key === key ? { ...item, weight: next } : item))
              }} onKeyDown={event => {
                if (event.key !== 'Enter') return
                event.preventDefault()
                event.currentTarget.blur()
              }} />
            <button type="button" onClick={() => commit(assignments.filter(item => item.key !== key))} aria-label={`移除${category.label}`}>×</button>
          </div>
        })}
        {!empty && !adding && <button type="button" disabled={!candidates.length} onClick={() => setAdding(true)}>添加分类</button>}
        <div className="note-category-footer">
          {!empty && <span className="note-category-swatch" title={tooltip}>
            <span aria-hidden="true" style={{ backgroundColor: color }} />{mapped ? `${mapped.displayName} ${color}` : '无颜色'}
          </span>}
          <button type="button" onClick={() => { close({ restoreFocus: false }); onManage() }}>管理分类</button>
        </div>
      </div>
    </div>
  </div>
}
