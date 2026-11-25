import React, { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type Sortable from 'sortablejs'
import { createEmptyNoteProgramChannel, normalizeNoteProgramChannel, type NoteProgramChannel, type NoteProgramRule } from '@/api/notes'
import {
  createNoteProgramEditor, formatIdInput, getAllowedOps, getDefaultOp, getFieldEnumOptions,
  getFieldMode, getMatcherField, getRangeValue, getRuleTemplates, getRuleTemplateValue,
  getTextFieldPlaceholder, getTimeExprAbsoluteValue, getTimeExprBoundary, getTimeExprOffset,
  getTimeExprUnit, getTimePointEditorValue, parseRuleIds, timePointEditorOptions,
  type NoteProgramFields, type NoteProgramOption, type RuleTemplateValue,
} from './noteProgramEditor'
import './noteProgramBar.css'

export const noteProgramBarDefaults = {
  title: '数据筛选',
  caption: '',
  helpText: '',
  hintText: '规则按顺序执行：添加会加入命中节点，移除会拿掉命中节点，筛选会只保留当前结果中命中的节点。',
  emptyText: '',
  hiddenLeadingRuleCount: 0,
  enableFullText: false,
  inlineRules: false,
  applyText: '应用程序',
  resetText: '恢复默认',
  loading: false,
}

interface NoteProgramBarProps extends Partial<typeof noteProgramBarDefaults> {
  modelValue?: NoteProgramChannel | null
  fieldOptions: NoteProgramFields
  onChange: (value: NoteProgramChannel) => void
  onApply: () => void
  onReset: () => void
}

const actions = [
  { value: 'include', label: '添加' },
  { value: 'exclude', label: '移除' },
  { value: 'filter', label: '筛选' },
]
const timeUnits = [
  { value: 'day', label: '日' },
  { value: 'week', label: '周' },
  { value: 'month', label: '月' },
  { value: 'year', label: '年' },
]
const timeBoundaries = [{ value: 'start', label: '起点' }, { value: 'end', label: '终点' }]
const widthStyle = (width: number) => ({ '--program-field-width': `${width}px` } as CSSProperties)

interface InputProps {
  label: string
  width: number
}

function ProgramSelect({ label, width, value, options, onChange, empty }: InputProps & {
  value: string
  options: readonly NoteProgramOption[]
  onChange: (value: string) => void
  empty?: string
}) {
  const hasValue = options.some(option => option.value === value)
  return <select aria-label={label} title={label} className="program-control" style={widthStyle(width)}
    value={value} onChange={event => onChange(event.currentTarget.value)}>
    {empty !== undefined && <option value="">{empty}</option>}
    {(!hasValue && (value || empty === undefined)) && <option value={value} hidden>{value}</option>}
    {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
  </select>
}

function ProgramText({ label, width, value, onChange }: InputProps & {
  value: string
  onChange: (value: string) => void
}) {
  return <input aria-label={label} placeholder={label} type="search" className="program-control" style={widthStyle(width)}
    value={value} onChange={event => onChange(event.currentTarget.value)} />
}

function ProgramNumber({ label, width, value, onChange }: InputProps & {
  value: number | undefined
  onChange: (value: number | undefined) => void
}) {
  const input = useRef<HTMLInputElement>(null)
  const submittedValue = useRef(value)
  const edited = useRef(false)
  useLayoutEffect(() => {
    const element = input.current
    if (!element) return
    if (document.activeElement !== element || submittedValue.current !== value) element.value = String(value ?? '')
    submittedValue.current = value
  }, [value])

  return <input ref={input} aria-label={label} title={label} type="number" step={1}
    className="program-control program-number" style={widthStyle(width)} defaultValue={value}
    onChange={event => {
      edited.current = true
      const next = event.currentTarget.valueAsNumber
      if (!Number.isFinite(next)) return
      submittedValue.current = next
      onChange(next)
    }}
    onBlur={event => {
      const needsDefault = edited.current && !Number.isFinite(event.currentTarget.valueAsNumber)
      edited.current = false
      if (!needsDefault) return
      event.currentTarget.value = '0'
      onChange(undefined)
    }} />
}

function IdInput({ rule, onChange }: { rule: NoteProgramRule; onChange: (ids: string[]) => void }) {
  const canonical = formatIdInput(rule)
  const [draft, setDraft] = useState<{ raw: string; canonical: string }>()
  const label = '多个节点 ID 用逗号分隔'
  return <input aria-label={label} placeholder={label} type="search" className="program-control" style={widthStyle(320)}
    value={draft?.canonical === canonical ? draft.raw : canonical}
    onChange={event => {
      const raw = event.currentTarget.value
      const ids = parseRuleIds(raw)
      setDraft({ raw, canonical: ids.join(', ') })
      onChange(ids)
    }} onBlur={() => setDraft(undefined)} />
}

function localDateTime(value: number | null) {
  if (value === null) return ''
  const date = new Date(value)
  if (!Number.isFinite(date.getTime())) return ''
  const two = (amount: number) => String(amount).padStart(2, '0')
  return `${date.getFullYear()}-${two(date.getMonth() + 1)}-${two(date.getDate())}T${two(date.getHours())}:${two(date.getMinutes())}:${two(date.getSeconds())}`
}

type Editor = ReturnType<typeof createNoteProgramEditor>

function ProgramTime({ rule, index, editor, rangeIndex }: {
  rule: NoteProgramRule
  index: number
  editor: Editor
  rangeIndex?: number
}) {
  const label = rangeIndex === 0 ? '开始时间' : rangeIndex === 1 ? '结束时间' : '选择时间'
  const kind = getTimePointEditorValue(rule, rangeIndex)
  return <div className="time-point-group">
    <ProgramSelect label={`${label}类型`} width={150} value={kind} options={timePointEditorOptions}
      onChange={value => editor.updateTimePointEditorValue(index, value, rangeIndex)} />
    {kind === 'absolute' && <input type="datetime-local" step={1} className="program-control"
      style={widthStyle(rangeIndex === undefined ? 200 : 190)} aria-label={label}
      value={localDateTime(getTimeExprAbsoluteValue(rule, rangeIndex))}
      onChange={event => editor.updateTimeExprAbsoluteValue(index, new Date(event.currentTarget.value).getTime(), rangeIndex)} />}
    {kind === 'custom_relative' && <>
      <ProgramSelect label={`${label}单位`} width={80} value={getTimeExprUnit(rule, rangeIndex)} options={timeUnits}
        onChange={value => editor.updateTimeExprUnit(index, value, rangeIndex)} />
      <ProgramNumber label={`${label}偏移`} width={100} value={getTimeExprOffset(rule, rangeIndex)}
        onChange={value => editor.updateTimeExprOffset(index, value, rangeIndex)} />
      <ProgramSelect label={`${label}边界`} width={90} value={getTimeExprBoundary(rule, rangeIndex)} options={timeBoundaries}
        onChange={value => editor.updateTimeExprBoundary(index, value, rangeIndex)} />
    </>}
  </div>
}

function RuleValue({ rule, index, editor, fieldOptions }: {
  rule: NoteProgramRule
  index: number
  editor: Editor
  fieldOptions: NoteProgramFields
}) {
  function setValue(value: string | number) {
    editor.patchRule(index, next => { next.matcher.value = value; next.matcher.values = [] })
  }
  const { matcher } = rule
  if (matcher.kind === 'id') {
    return <IdInput rule={rule} onChange={ids => editor.patchRule(index, next => { next.matcher.ids = ids })} />
  }
  if (matcher.kind === 'full_text_contains') {
    return <ProgramText label="搜索标题或正文" width={320} value={String(matcher.value ?? '')} onChange={setValue} />
  }
  if (matcher.kind !== 'field') return null

  const field = getMatcherField(rule)
  const mode = getFieldMode(field)
  const range = matcher.op === 'between'
  let input: ReactNode
  if (mode === 'time') {
    input = range
      ? <div className="program-range">
        <ProgramTime rule={rule} index={index} editor={editor} rangeIndex={0} />
        <span className="range-separator">至</span>
        <ProgramTime rule={rule} index={index} editor={editor} rangeIndex={1} />
      </div>
      : <ProgramTime rule={rule} index={index} editor={editor} />
  } else if (mode === 'number') {
    input = range
      ? <div className="program-range">
        <ProgramNumber label="最小值" width={130} value={getRangeValue(matcher.values, 0)}
          onChange={value => editor.updateNumberRange(index, 0, value)} />
        <span className="range-separator">至</span>
        <ProgramNumber label="最大值" width={130} value={getRangeValue(matcher.values, 1)}
          onChange={value => editor.updateNumberRange(index, 1, value)} />
      </div>
      : <ProgramNumber label="比较值" width={150} value={Number(matcher.value ?? 0)} onChange={value => setValue(value ?? 0)} />
  } else if (mode === 'text') {
    input = <ProgramText label={getTextFieldPlaceholder(field)} width={280} value={String(matcher.value ?? '')} onChange={setValue} />
  } else {
    input = <ProgramSelect label="匹配值" width={150} value={String(matcher.value ?? '')}
      options={getFieldEnumOptions(field, fieldOptions)} empty="请选择"
      onChange={value => editor.patchRule(index, next => { next.matcher.value = value })} />
  }
  return <>
    <ProgramSelect label="比较方式" width={110} value={matcher.op || getDefaultOp(field)} options={getAllowedOps(field)}
      onChange={value => editor.updateFieldOp(index, value)} />
    {input}
  </>
}

function useSortableRules(list: React.RefObject<HTMLDivElement | null>, count: number, move: (from: number, to: number) => void) {
  const latestMove = useRef(move)
  useLayoutEffect(() => { latestMove.current = move })
  useEffect(() => {
    const element = list.current
    if (count < 2 || !element) return
    let active = true
    let sortable: Sortable | undefined
    void import('sortablejs').then(({ default: SortableList }) => {
      if (!active) return
      sortable = SortableList.create(element, {
        draggable: '.rule-row',
        handle: '.sortable-order-handle',
        animation: 150,
        onEnd({ oldIndex: from, newIndex: to }) {
          if (from === undefined || to === undefined || from === to) return
          const moved = element.children[to]
          if (!moved) return
          // Restore React's expected DOM before applying the new controlled order.
          element.insertBefore(moved, element.children[from + (from > to ? 1 : 0)] ?? null)
          latestMove.current(from, to)
        },
      })
    }).catch(() => { /* The keyboard order controls remain available. */ })
    return () => { active = false; sortable?.destroy() }
  }, [count, list])
}

export function NoteProgramBar({ modelValue, fieldOptions, onChange, onApply, onReset, ...options }: NoteProgramBarProps) {
  const {
    title, caption, helpText, hintText, emptyText, hiddenLeadingRuleCount, enableFullText,
    inlineRules, applyText, resetText, loading,
  } = { ...noteProgramBarDefaults, ...options }
  const [edit, setEdit] = useState<{ source: typeof modelValue; channel: NoteProgramChannel }>()
  const channel = edit?.source === modelValue && edit
    ? edit.channel
    : normalizeNoteProgramChannel(modelValue ?? createEmptyNoteProgramChannel(false))
  const hiddenCount = Math.min(Math.max(0, hiddenLeadingRuleCount), channel.rules.length)
  const rules = channel.rules.slice(hiddenCount)
  const templates = getRuleTemplates(enableFullText)
  const editor = createNoteProgramEditor(channel, hiddenCount, next => {
    // Keep typed values in place while the Vue host commits its v-model update.
    setEdit({ source: modelValue, channel: next })
    onChange(next)
  })

  const list = useRef<HTMLDivElement>(null)
  const focusIndex = useRef<number | undefined>(undefined)
  function move(from: number, to: number) {
    if (to < 0 || to >= rules.length || from === to) return
    if (list.current?.children[from]?.contains(document.activeElement)) focusIndex.current = to
    editor.moveRule(hiddenCount + from, hiddenCount + to)
  }
  useLayoutEffect(() => {
    if (focusIndex.current === undefined) return
    list.current?.children[focusIndex.current]?.querySelector<HTMLButtonElement>('.sortable-order-handle')?.focus()
    focusIndex.current = undefined
  }, [channel])
  useSortableRules(list, rules.length, move)

  const controls = <div className="program-actions">
    <button type="button" className="program-button program-button-add" onClick={editor.addRule}>
      <span aria-hidden="true">＋</span>添加
    </button>
    {applyText && <button type="button" className="program-button program-button-apply"
      disabled={loading} aria-busy={loading} onClick={onApply}>{applyText}</button>}
    {!inlineRules && <button type="button" className="program-button" onClick={onReset}>{resetText}</button>}
  </div>

  return <section className={`program-bar${inlineRules ? ' is-inline-rules' : ''}`} aria-label={title || undefined}>
    {(title || helpText || caption || inlineRules) && <div className="program-header">
      <div className="program-title-row">
        {title && <div className="program-title">{title}</div>}
        {inlineRules && <button type="button" className="program-button" onClick={onReset}>{resetText}</button>}
        {helpText && <div className="program-inline-help">{helpText}</div>}
      </div>
      {caption && <div className="program-caption">{caption}</div>}
    </div>}
    {hintText && <div className="program-hint">{hintText}</div>}
    {rules.length ? <>
      <div ref={list} className="rule-list">
        {rules.map((rule, visibleIndex) => {
          const index = visibleIndex + hiddenCount
          return <div className={`rule-row${rule.enabled === false ? ' is-disabled-rule' : ''}`} key={`${index}-${rule.matcher.kind}`}>
            {rules.length > 1 && <button type="button" className="sortable-order-handle"
              title="拖动排序，也可用上下方向键" aria-label={`调整第 ${visibleIndex + 1} 条规则的顺序`}
              onKeyDown={event => {
                if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
                event.preventDefault()
                move(visibleIndex, visibleIndex + (event.key === 'ArrowUp' ? -1 : 1))
              }}>⠿</button>}
            {inlineRules && <input type="checkbox" className="rule-enabled" aria-label={`启用第 ${visibleIndex + 1} 条规则`}
              checked={rule.enabled !== false} onChange={event => editor.setRuleEnabled(index, event.currentTarget.checked)} />}
            <div className="rule-fields">
              <ProgramSelect label="规则动作" width={90} value={rule.action} options={actions}
                onChange={value => editor.updateRuleAction(index, value)} />
              <ProgramSelect label="匹配字段" width={150} value={getRuleTemplateValue(rule)} options={templates}
                onChange={value => editor.replaceRuleTemplate(index, value as RuleTemplateValue)} />
              <RuleValue rule={rule} index={index} editor={editor} fieldOptions={fieldOptions} />
            </div>
            <div className="row-actions">
              <button type="button" className="program-button program-button-delete" aria-label="删除规则"
                onClick={() => editor.removeRule(index)}>×</button>
            </div>
          </div>
        })}
      </div>
      {controls}
    </> : <div className="empty-rules">
      {emptyText || (hiddenLeadingRuleCount > 0 ? '当前没有附加规则，当前视图会显示全部已加载结果。' : '当前没有附加规则，筛选链会从空结果开始。')}
      {controls}
    </div>}
  </section>
}
