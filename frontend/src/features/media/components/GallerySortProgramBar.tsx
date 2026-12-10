import React, { useId, useLayoutEffect, useRef, useState } from 'react'
import { useHoverIntent } from '@/components/overlay/useHoverIntent'
import { createDefaultGallerySortProgram, getGallerySortFieldLabel, type GallerySortField } from '@/features/media/imageGalleryModel'
import { useControlledSortable } from '@/utils/useControlledSortable'
import styles from './gallerySortProgram.module.css'

interface SortRule {
  field: string
  direction: 'asc' | 'desc'
  nulls: 'first' | 'last'
}

export interface SortProgram {
  rules: SortRule[]
}

interface SortFieldOption {
  value: string
  label: string
}

export interface GallerySortProgramBarProps {
  modelValue?: SortProgram | null
  title?: string
  caption?: string
  helpText?: string
  emptyText?: string
  resetText?: string
  showCaption?: boolean
  showHelpText?: boolean
  showHint?: boolean
  fieldOptions?: readonly SortFieldOption[]
  defaultProgram?: SortProgram | null
  collapseMetaToTooltip?: boolean
  onChange: (value: SortProgram) => void
}

const mediaFields: GallerySortField[] = [
  'random', 'duplicate_cluster', 'weight', 'modified_at', 'size', 'duration', 'relative_path',
  'name', 'folder_path', 'kind', 'resolution_area', 'width', 'height',
]
const mediaFieldOptions = mediaFields.map(value => ({ value, label: getGallerySortFieldLabel(value) }))
const hint = '规则按顺序比较，前面的规则优先；只有前面结果相同，后面的规则才会继续参与排序。'

export function GallerySortProgramBar({
  modelValue, title = '排序规则', caption, helpText, emptyText = '当前没有排序规则，会回退到稳定的默认顺序。',
  resetText = '恢复默认', showCaption = true, showHelpText = true, showHint = true, fieldOptions,
  defaultProgram, collapseMetaToTooltip, onChange,
}: GallerySortProgramBarProps) {
  const options = fieldOptions?.length ? fieldOptions : mediaFieldOptions
  const fallbackField = options[0]?.value ?? 'name'
  const defaults = defaultProgram?.rules.length ? defaultProgram : createDefaultGallerySortProgram()
  function normalize(rules: SortRule[]) {
    return rules.map(rule => ({
      field: typeof rule?.field === 'string' && rule.field ? rule.field : fallbackField,
      direction: rule?.direction === 'asc' ? 'asc' : 'desc',
      nulls: rule?.nulls === 'first' ? 'first' : 'last',
    } satisfies SortRule))
  }
  const [edit, setEdit] = useState<{ source: typeof modelValue; rules: SortRule[] }>()
  const rules = edit && edit.source === modelValue
    ? edit.rules : normalize(Array.isArray(modelValue?.rules) ? modelValue.rules : defaults.rules)
  const list = useRef<HTMLDivElement>(null)
  const focusIndex = useRef<number | null>(null)
  const hintId = useId()
  const hintTip = useRef<HTMLSpanElement>(null)

  function update(next: SortRule[]) {
    setEdit({ source: modelValue, rules: next })
    onChange({ rules: next })
  }

  function patchRule(index: number, patch: Partial<SortRule>) {
    update(rules.map((rule, position) => position === index ? { ...rule, ...patch } : rule))
  }

  function addRule() {
    const used = new Set(rules.map(rule => rule.field))
    const field = options.find(option => !used.has(option.value))?.value ?? fallbackField
    update([...rules, { field, direction: 'desc', nulls: 'last' }])
  }

  function move(from: number, to: number) {
    const rule = rules[from]
    if (!rule || from === to || to < 0 || to >= rules.length) return
    if (list.current?.children[from]?.contains(document.activeElement)) focusIndex.current = to
    const next = rules.slice()
    next.splice(from, 1)
    next.splice(to, 0, rule)
    update(next)
  }

  useControlledSortable(list, rules.length > 1, `.${styles.rule}`, move, styles.ghost)
  useLayoutEffect(() => {
    if (focusIndex.current === null) return
    list.current?.children[focusIndex.current]?.querySelector<HTMLButtonElement>('.sortable-order-handle')?.focus()
    focusIndex.current = null
  }, [rules])

  const help = showHelpText && helpText
  const captionText = showCaption && caption
  const hintLines = [help, captionText, showHint && hint].filter(Boolean)
  const { open: hintOpen, openNow, closeNow, triggerHandlers, overlayHandlers }
    = useHoverIntent({ openDelay: 120, closeDelay: 220, overlayRef: hintTip })

  return <section className={styles.bar} aria-label={`${title}编辑器`} data-gallery-sort-editor>
    <header className={styles.meta}>
      <div className={styles.titleRow}>
        <strong className={styles.title}>{title}</strong>
        {collapseMetaToTooltip && hintLines.length > 0 && <span className={styles.info} data-open={hintOpen}>
          <button type="button" aria-label={`${title}说明`} aria-describedby={hintOpen ? hintId : undefined}
            {...triggerHandlers} onFocus={openNow} onBlur={closeNow}
            onClick={() => { if (hintOpen) closeNow(); else openNow() }}>?</button>
          <span ref={hintTip} id={hintId} role="tooltip" className={styles.tooltip} {...overlayHandlers}>
            {hintLines.map((line, index) => <span key={index}>{line}</span>)}
          </span>
        </span>}
      </div>
      {!collapseMetaToTooltip && help && <div className={styles.detail}>{help}</div>}
      {!collapseMetaToTooltip && captionText && <div className={styles.detail}>{captionText}</div>}
    </header>
    {!collapseMetaToTooltip && showHint && <div className={styles.hint}>{hint}</div>}
    <div className={styles.list}>
      {rules.length ? <div ref={list} className={styles.rules}>
        {rules.map((rule, index) => {
          const order = String(index + 1).padStart(String(rules.length).length, '0')
          return <div key={index} className={styles.rule}>
            <button type="button" className={`${styles.handle} sortable-order-handle`}
              title={`拖拽调整顺序（当前第 ${order} 项）`} aria-label={`拖拽调整顺序，当前第 ${order} 项`}
              onKeyDown={event => {
                if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
                event.preventDefault()
                move(index, index + (event.key === 'ArrowUp' ? -1 : 1))
              }}>{order}</button>
            <select className={`${styles.control} ${styles.field}`} value={rule.field} aria-label={`第 ${order} 项排序字段`}
              onChange={event => patchRule(index, { field: event.currentTarget.value })}>
              {!options.some(option => option.value === rule.field) && <option value={rule.field} hidden>{rule.field}</option>}
              {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
            <select className={`${styles.control} ${styles.direction}`} value={rule.direction} aria-label={`第 ${order} 项排序方向`}
              onChange={event => patchRule(index, { direction: event.currentTarget.value === 'asc' ? 'asc' : 'desc' })}>
              <option value="asc">升序</option><option value="desc">降序</option>
            </select>
            <button type="button" className={styles.remove} aria-label={`删除第 ${order} 项规则`}
              onClick={() => update(rules.filter((_, position) => position !== index))}>
              <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 4.5h11m-9.5 0 .6 9h6.8l.6-9M6 4.5v-2h4v2M6.6 6.8v4.5m2.8-4.5v4.5" /></svg>
            </button>
          </div>
        })}
      </div> : emptyText && <div className={styles.detail}>{emptyText}</div>}
      <div className={styles.actions}>
        <button type="button" className={styles.add} onClick={addRule}><span aria-hidden="true">＋</span> 添加</button>
        <button type="button" onClick={() => update(normalize(defaults.rules))}>{resetText}</button>
      </div>
    </div>
  </section>
}
