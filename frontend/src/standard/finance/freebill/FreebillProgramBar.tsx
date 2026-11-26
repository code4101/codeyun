import React, { useLayoutEffect, useRef } from 'react'
import Sortable from 'sortablejs'
import { FreebillFilterControl, type FilterControl } from './FreebillFilterControl'
import './freebillProgramBar.css'

import {
  cloneFreebillProgramChannel,
  createFreebillProgramRule,
  normalizeFreebillProgramChannel,
  type FreebillFilterOptions,
  type FreebillProgramChannel,
  type FreebillProgramOperator,
  type FreebillProgramRule,
} from '@/api/freebill'

type FieldMode = 'all' | 'full_text' | 'text' | 'enum' | 'date' | 'number'

export interface FreebillProgramFieldOption {
  value: string
  label: string
  field?: string
  mode: FieldMode
  enumKey?: 'sources' | 'directions' | 'types' | 'categories'
}

const ALL_FIELD_VALUE = '__all'
const FULL_TEXT_FIELD_VALUE = '__full_text'

export interface FreebillProgramBarProps {
  modelValue?: FreebillProgramChannel | null
  title: string
  helpText?: string
  applyText?: string
  resetText?: string
  loading?: boolean
  showApply?: boolean
  showReset?: boolean
  filterOptions?: FreebillFilterOptions
  fieldOptions?: readonly FreebillProgramFieldOption[]
  className?: string
  onChange: (program: FreebillProgramChannel) => void
  onApply?: () => void
  onReset?: () => void
  titleAction?: { label: string; run: () => void }
}

const defaultFieldOptions: FreebillProgramFieldOption[] = [
  { value: ALL_FIELD_VALUE, label: '全部记录', mode: 'all' },
  { value: 'create_time', label: '交易时间', field: 'create_time', mode: 'date' },
  { value: 'source', label: '来源', field: 'source', mode: 'enum', enumKey: 'sources' },
  { value: 'direction', label: '收支', field: 'direction', mode: 'enum', enumKey: 'directions' },
  { value: 'standard_nature', label: '类型', field: 'standard_nature', mode: 'enum', enumKey: 'types' },
  { value: 'type', label: '分类', field: 'type', mode: 'enum', enumKey: 'categories' },
  { value: FULL_TEXT_FIELD_VALUE, label: '全文搜索', mode: 'full_text' },
  { value: 'counterparty', label: '交易对方', field: 'counterparty', mode: 'text' },
  { value: 'product_name', label: '商品', field: 'product_name', mode: 'text' },
  { value: 'amount', label: '金额', field: 'amount', mode: 'number' },
  { value: 'status', label: '状态', field: 'status', mode: 'text' },
]

const emptyFilters: FreebillFilterOptions = { sources: [], directions: [], types: [], categories: [] }
const options = (pairs: readonly (readonly [string, string])[]) => pairs.map(([value, label]) => ({ value, label }))
const ruleActions = options([['include', '包含'], ['exclude', '排除'], ['filter', '筛选']])
const comparisons = [['gte', '≥'], ['lte', '≤'], ['eq', '=']] as const
const operators = {
  date: options([['between', '范围'], ['year', '按年查看'], ...comparisons]),
  number: options([['between', '范围'], ...comparisons]),
  enum: options([['eq', '='], ['neq', '≠']]),
  text: options([['contains', '包含'], ['not_contains', '不包含'], ['eq', '='], ['neq', '≠']]),
}
export default function FreebillProgramBar({
  modelValue, title, helpText, applyText = '执行', resetText = '恢复默认', loading, showApply = true, showReset = true,
  filterOptions = emptyFilters, fieldOptions, className, onChange, onApply, onReset, titleAction,
}: FreebillProgramBarProps) {
  const programValue = normalizeFreebillProgramChannel(modelValue)
  const resolvedFieldOptions = fieldOptions?.length ? fieldOptions : defaultFieldOptions
  const ruleList = useRef<HTMLDivElement>(null)
  const move = useRef(moveRule)
  move.current = moveRule
  const sortableEnabled = programValue.rules.length > 1
  useLayoutEffect(() => {
    const list = ruleList.current
    if (!list || !sortableEnabled) return
    const sortable = Sortable.create(list, {
      handle: '.sortable-order-handle', ghostClass: 'freebill-program-ghost', animation: 150,
      onEnd({ item, oldIndex, newIndex }) {
        if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
        const siblings = Array.from(list.children).filter(child => child !== item)
        // Sortable temporarily moves the element. Restore it before React reconciles the new order.
        list.insertBefore(item, siblings[oldIndex] ?? null)
        move.current(oldIndex, newIndex)
      },
    })
    return () => sortable.destroy()
  }, [sortableEnabled])

  function emitProgram(program: FreebillProgramChannel) {
    onChange(normalizeFreebillProgramChannel(program))
  }

  function updateProgram(mutator: (draft: FreebillProgramChannel) => void) {
    const draft = cloneFreebillProgramChannel(programValue)
    mutator(draft)
    emitProgram(draft)
  }

  function getFieldOptionByValue(value: string) {
    return resolvedFieldOptions.find((option) => option.value === value) ?? resolvedFieldOptions[0]
  }

  function getFieldOptionByRule(rule: FreebillProgramRule) {
    if (rule.matcher.kind === 'all') return getFieldOptionByValue(ALL_FIELD_VALUE)
    if (rule.matcher.kind === 'full_text_contains') return getFieldOptionByValue(FULL_TEXT_FIELD_VALUE)
    return resolvedFieldOptions.find((option) => option.field === rule.matcher.field || option.value === rule.matcher.field)
      ?? getFieldOptionByValue(ALL_FIELD_VALUE)
  }

  function getRuleFieldValue(rule: FreebillProgramRule) {
    return getFieldOptionByRule(rule)?.value ?? ALL_FIELD_VALUE
  }

  function getRuleMode(rule: FreebillProgramRule): FieldMode {
    return getFieldOptionByRule(rule)?.mode ?? 'all'
  }

  function getDefaultFieldValue() {
    return resolvedFieldOptions.find((option) => option.mode === 'date')?.value
      ?? resolvedFieldOptions.find((option) => option.mode === 'full_text')?.value
      ?? resolvedFieldOptions[0]?.value
      ?? ALL_FIELD_VALUE
  }

  function createRuleForField(value: string): FreebillProgramRule {
    const option = getFieldOptionByValue(value)
    if (!option || option.mode === 'all') return createFreebillProgramRule('include', 'all')
    if (option.mode === 'full_text') {
      return {
        action: 'filter',
        matcher: {
          kind: 'full_text_contains',
          value: '',
          values: [],
          ignore_case: true,
        },
      }
    }
    return {
      action: 'filter',
      matcher: {
        kind: 'field',
        field: option.field ?? option.value,
        op: getDefaultOperator(option.mode),
        value: option.mode === 'number' ? 0 : '',
        values: [],
        ignore_case: true,
      },
    }
  }

  function getDefaultOperator(mode: FieldMode): FreebillProgramOperator | null {
    if (mode === 'date' || mode === 'number') return 'between'
    if (mode === 'enum') return 'eq'
    if (mode === 'text') return 'contains'
    return null
  }

  function addRule() {
    updateProgram((draft) => {
      draft.rules.push(createRuleForField(getDefaultFieldValue()))
    })
  }

  function removeRule(index: number) {
    updateProgram((draft) => {
      draft.rules.splice(index, 1)
    })
  }

  function moveRule(fromIndex: number, toIndex: number) {
    updateProgram((draft) => {
      if (fromIndex < 0 || fromIndex >= draft.rules.length || toIndex < 0 || toIndex >= draft.rules.length) return
      const [rule] = draft.rules.splice(fromIndex, 1)
      if (rule) draft.rules.splice(toIndex, 0, rule)
    })
  }

  function patchRule(index: number, mutator: (rule: FreebillProgramRule) => void) {
    updateProgram((draft) => {
      const rule = draft.rules[index]
      if (!rule) return
      mutator(rule)
    })
  }

  function updateRuleAction(index: number, value: string) {
    patchRule(index, (rule) => {
      rule.action = value === 'exclude' || value === 'filter' ? value : 'include'
    })
  }

  function replaceRuleField(index: number, value: string) {
    updateProgram((draft) => {
      const previousAction = draft.rules[index]?.action
      draft.rules[index] = createRuleForField(value)
      if (previousAction && draft.rules[index]) {
        draft.rules[index].action = previousAction
      }
    })
  }

  function updateRuleOp(index: number, value: string) {
    patchRule(index, (rule) => {
      rule.matcher.op = value as FreebillProgramOperator
      if (value === 'between') {
        rule.matcher.value = undefined
        rule.matcher.values = Array.isArray(rule.matcher.values) ? rule.matcher.values : []
      } else if (value === 'year') {
        rule.matcher.value = getRuleYearValue(rule)
        rule.matcher.values = []
      } else {
        rule.matcher.values = []
      }
    })
  }

  function updateRuleValue(index: number, value: unknown) {
    patchRule(index, (rule) => {
      rule.matcher.value = value
      rule.matcher.values = []
    })
  }

  function updateRuleValues(index: number, values: unknown[]) {
    patchRule(index, (rule) => {
      rule.matcher.value = undefined
      rule.matcher.values = values
    })
  }

  function getRuleYearValue(rule: FreebillProgramRule) {
    const candidates = [
      rule.matcher.value,
      ...(Array.isArray(rule.matcher.values) ? rule.matcher.values : []),
    ]
    for (const candidate of candidates) {
      const year = parseYearValue(candidate)
      if (year !== null) return year
    }
    return new Date().getFullYear()
  }

  function parseYearValue(value: unknown) {
    const text = String(value ?? '').trim()
    if (!text) return null
    const match = text.match(/^\d{1,4}/)
    if (!match) return null
    const year = Number(match[0])
    if (!Number.isInteger(year) || year < 1 || year > 9999) return null
    return year
  }

  function updateRuleYearValue(index: number, value: number | undefined) {
    const year = Number(value)
    updateRuleValue(index, Number.isInteger(year) && year >= 1 && year <= 9999 ? year : '')
  }

  function getRuleValues(rule: FreebillProgramRule) {
    return Array.isArray(rule.matcher.values) ? rule.matcher.values.map((item) => String(item || '')) : []
  }

  function getNumberRangeValue(rule: FreebillProgramRule, index: number) {
    const value = Array.isArray(rule.matcher.values) ? rule.matcher.values[index] : undefined
    const numberValue = Number(value)
    return Number.isFinite(numberValue) ? numberValue : undefined
  }

  function updateNumberRangeValue(index: number, valueIndex: number, value: number | undefined) {
    patchRule(index, (rule) => {
      const values = Array.isArray(rule.matcher.values) ? [...rule.matcher.values] : []
      values[valueIndex] = value ?? ''
      rule.matcher.values = values
      rule.matcher.value = undefined
    })
  }

  function getEnumOptions(rule: FreebillProgramRule) {
    const option = getFieldOptionByRule(rule)
    if (!option?.enumKey) return []
    return filterOptions[option.enumKey] ?? []
  }

  const control = (spec: FilterControl) => <FreebillFilterControl spec={spec} />

  function renderRule(rule: FreebillProgramRule, index: number) {
    const mode = getRuleMode(rule)
    const operator = rule.matcher.op || getDefaultOperator(mode)
    return <div key={index + '-' + rule.matcher.kind + '-' + rule.matcher.field} className="rule-row">
      {control({ kind: 'order', index, total: programValue.rules.length, move: moveRule })}
      {control({ kind: 'select', className: 'action-select', label: '规则动作', value: rule.action,
        options: ruleActions, change: value => updateRuleAction(index, value) })}
      {control({ kind: 'select', className: 'field-select', label: '规则字段', value: getRuleFieldValue(rule),
        options: resolvedFieldOptions, change: value => replaceRuleField(index, value) })}
      {(mode === 'date' || mode === 'number' || mode === 'enum' || mode === 'text') &&
        control({ kind: 'select', className: 'op-select', label: '比较方式', value: operator ?? '',
          options: operators[mode], change: value => updateRuleOp(index, value) })}
      {mode === 'date' && (operator === 'between'
        ? control({ kind: 'date-range', value: getRuleValues(rule), change: values => updateRuleValues(index, values) })
        : operator === 'year'
          ? control({ kind: 'number', className: 'year-input', label: '年份', value: getRuleYearValue(rule), year: true,
            change: value => updateRuleYearValue(index, value) })
          : control({ kind: 'date', value: String(rule.matcher.value || ''), change: value => updateRuleValue(index, value) }))}
      {mode === 'enum' && control({ kind: 'select', className: 'value-select', label: '规则值',
        value: String(rule.matcher.value || ''), options: getEnumOptions(rule).map(value => ({ label: value, value })),
        searchable: true, change: value => updateRuleValue(index, value) })}
      {mode === 'number' && (operator === 'between' ? <div className="number-range">
        {control({ kind: 'number', label: '最小值', value: getNumberRangeValue(rule, 0),
          change: value => updateNumberRangeValue(index, 0, value) })}
        <span>至</span>
        {control({ kind: 'number', label: '最大值', value: getNumberRangeValue(rule, 1),
          change: value => updateNumberRangeValue(index, 1, value) })}
      </div> : control({ kind: 'number', label: '规则值', className: 'number-single', value: Number(rule.matcher.value || 0),
        change: value => updateRuleValue(index, value ?? '') }))}
      {(mode === 'text' || mode === 'full_text') && control({
        kind: 'text', value: String(rule.matcher.value || ''),
        placeholder: mode === 'full_text' ? '搜索对方、商品、备注、单号' : '关键字',
        change: value => updateRuleValue(index, value),
      })}
      <div className="row-actions">{control({ kind: 'button', label: '删除规则', icon: 'remove', click: () => removeRule(index) })}</div>
    </div>
  }

  return <div className={['freebill-program-bar', className].filter(Boolean).join(' ')}>
    <div className="program-header"><div className="program-title-row">
      <h2>{title}</h2>
      {helpText && control({ kind: 'help', text: helpText })}
      {control({ kind: 'button', className: 'title-add-button', label: '新增规则', icon: 'add', click: addRule })}
      {titleAction && control({ kind: 'button', className: 'program-title-action', label: titleAction.label, click: titleAction.run })}
    </div></div>
    {programValue.rules.length
      ? <div ref={ruleList} className="rule-list">{programValue.rules.map(renderRule)}</div>
      : <div className="empty-rules">当前没有规则。</div>}
    {(showApply || showReset) && <div className="program-actions">
      {showApply && onApply && control({ kind: 'button', label: applyText, appearance: 'primary', loading, click: onApply })}
      {showReset && onReset && control({ kind: 'button', label: resetText, click: onReset })}
    </div>}
  </div>
}

