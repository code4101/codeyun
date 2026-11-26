import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import Sortable from 'sortablejs'
import type {
  FreebillInterpretRule,
  FreebillInterpretRuleMatcher,
  FreebillInterpretRuleMatcherKind,
  FreebillInterpretRuleOperator,
  FreebillInterpretRulesPayload,
  FreebillStandardDirection,
  FreebillStandardNature,
} from '@/api/freebill'
import { FreebillDialog } from './FreebillDialog'
import { FREEBILL_INTERPRET_DIRECTIONS } from './freebillManualOverrides'
import { FREEBILL_TREND_NATURES } from './trendPresentation'
import {
  getBuiltInRuleGroups,
  getBuiltInRuleResultText,
  getInterpretRuleFieldMode,
  normalizeInterpretRuleDraft,
  normalizeInterpretRulesForSave,
  resolveInterpretRuleOptions,
  type FreebillInterpretRuleOperations,
} from './interpretRuleDraft'
import './freebillInterpretRules.css'

const matcherKinds = [
  { value: 'field', label: '字段' },
  { value: 'full_text_contains', label: '全文' },
  { value: 'all', label: '全部' },
  { value: 'none', label: '无' },
] satisfies Array<{ value: FreebillInterpretRuleMatcherKind; label: string }>

const numberOperators = ['eq', 'neq', 'gt', 'gte', 'lt', 'lte']
const textOperators = ['eq', 'neq', 'contains', 'not_contains']

type RuleOptions = ReturnType<typeof resolveInterpretRuleOptions>
type RuleRow = { key: number; rule: FreebillInterpretRule }
type Draft = {
  options: RuleOptions
  signed: boolean
  builtIn: FreebillInterpretRulesPayload['built_in_rules']
  rows: RuleRow[]
}

function RuleSelect({ label, value, options, className, placeholder, change }: {
  label: string
  value?: string | null
  options: readonly { value: string; label: string }[]
  className: string
  placeholder?: string
  change: (value: string) => void
}) {
  return <div className={`interpret-rule-select ${className}`}>
    <select aria-label={label} value={value ?? ''} onChange={event => change(event.currentTarget.value)}>
      {placeholder && <option value="">{placeholder}</option>}
      {value && !options.some(option => option.value === value) && <option value={value} hidden>{value}</option>}
      {options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
    </select>
  </div>
}

const directions = FREEBILL_INTERPRET_DIRECTIONS.map(value => ({ value, label: value }))
const natures = FREEBILL_TREND_NATURES.map(value => ({ value, label: value }))

function RuleEditor({ rule, index, total, options, update, remove, move }: {
  rule: FreebillInterpretRule
  index: number
  total: number
  options: RuleOptions
  update: (patch: Partial<FreebillInterpretRule>) => void
  remove: () => void
  move: (from: number, to: number) => void
}) {
  const { matcher } = rule
  const mode = getInterpretRuleFieldMode(options.fields, matcher.field)
  const operators = (mode === 'number' ? numberOperators : textOperators)
  const order = String(index + 1).padStart(total < 10 ? 1 : String(total).length, '0')

  function updateMatcher(patch: Partial<FreebillInterpretRuleMatcher>) {
    update({ matcher: { ...matcher, ...patch } })
  }

  function changeField(field: string, kind: FreebillInterpretRuleMatcherKind = 'field') {
    const numeric = getInterpretRuleFieldMode(options.fields, field) === 'number'
    updateMatcher({ kind, field, op: numeric ? 'gte' : 'contains', value: numeric ? 0 : '' })
  }

  function changeKind(kind: FreebillInterpretRuleMatcherKind) {
    if (kind === 'field') {
      changeField(matcher.field || 'product_name')
    } else {
      updateMatcher({ kind, field: null, op: null,
        value: kind === 'full_text_contains' && typeof matcher.value === 'string' ? matcher.value : '' })
    }
  }

  const text = matcher.value == null ? '' : String(matcher.value)
  return <div className="interpret-rule-row">
    <button type="button" className="sortable-order-handle" aria-label={`拖拽调整顺序，当前第 ${order} 项`}
      title={`拖拽调整顺序（当前第 ${order} 项）`} onKeyDown={event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
        const next = index + (event.key === 'ArrowUp' ? -1 : 1)
        event.preventDefault()
        if (next >= 0 && next < total) move(index, next)
      }}>{order}</button>
    <input type="checkbox" aria-label="启用规则" checked={rule.enabled} onChange={event => update({ enabled: event.currentTarget.checked })} />
    <input className="interpret-rule-name" aria-label="规则名" placeholder="规则名" value={rule.name}
      onChange={event => update({ name: event.currentTarget.value })} />
    <RuleSelect label="匹配方式" className="interpret-rule-kind" value={matcher.kind} options={matcherKinds}
      change={value => changeKind(value as FreebillInterpretRuleMatcherKind)} />
    {matcher.kind === 'field' ? <>
      <RuleSelect label="字段" className="interpret-rule-field" value={matcher.field} options={options.fields} change={changeField} />
      <RuleSelect label="运算符" className="interpret-rule-op" value={matcher.op}
        options={options.operators.filter(item => operators.includes(item.value))}
        change={value => updateMatcher({ op: value as FreebillInterpretRuleOperator })} />
      {mode === 'number' ? <input key="number" type="number" step="any" className="interpret-rule-value" aria-label="匹配值"
        value={(typeof matcher.value === 'number' || (typeof matcher.value === 'string' && Number.isFinite(Number(text)))) ? text : ''}
        onChange={event => updateMatcher({ value: Number.isFinite(event.currentTarget.valueAsNumber) ? event.currentTarget.valueAsNumber : null })} />
        : <input key="text" className="interpret-rule-value" aria-label="匹配值" placeholder="匹配值" value={text}
          onChange={event => updateMatcher({ value: event.currentTarget.value })} />}
    </> : matcher.kind === 'full_text_contains' ? <input className="interpret-rule-value is-wide" aria-label="全文包含"
      placeholder="全文包含" value={text} onChange={event => updateMatcher({ value: event.currentTarget.value })} />
      : <span className="interpret-rule-static">直接匹配</span>}
    <RuleSelect label="收支" className="interpret-rule-result" value={rule.set_direction} options={directions}
      placeholder="收支" change={value => update({ set_direction: (value || null) as FreebillStandardDirection | null })} />
    <RuleSelect label="类型" className="interpret-rule-result" value={rule.set_nature} options={natures}
      placeholder="类型" change={value => update({ set_nature: (value || null) as FreebillStandardNature | null })} />
    <span className="interpret-rule-count">{(rule.match_count ?? 0).toLocaleString()} 条</span>
    <button type="button" className="interpret-rule-button is-delete" aria-label="删除规则" onClick={remove}>删</button>
  </div>
}

function ruleRequestError(error: unknown): string {
  const candidate = error as { response?: { data?: { detail?: unknown } }; message?: string } | null
  const detail = candidate?.response?.data?.detail
  return (typeof detail === 'string' && detail) || candidate?.message || '读取失败'
}

export default function FreebillInterpretRules({ operations, close }: {
  operations: FreebillInterpretRuleOperations
  close: () => void
}) {
  const [draft, setDraft] = useState<Draft | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [write, setWrite] = useState<'save' | 'apply' | null>(null)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const sequence = useRef(0)
  const list = useRef<HTMLDivElement>(null)
  const busy = write !== null
  const sortableEnabled = (draft?.rows.length ?? 0) > 1 && !busy

  useEffect(() => {
    let current = true
    void operations.load().then(payload => {
      if (!current) return
      setDraft({
        options: resolveInterpretRuleOptions(payload),
        signed: payload.settings?.signed_category_values ?? false,
        builtIn: payload.built_in_rules ?? [],
        rows: (payload.rules ?? []).map((rule, index) => ({ key: ++sequence.current, rule: normalizeInterpretRuleDraft(rule, index) })),
      })
    }).catch(reason => { if (current) setError(ruleRequestError(reason)) })
    return () => { current = false }
  }, [operations, attempt])

  useLayoutEffect(() => {
    const node = list.current
    if (!node || !sortableEnabled) return
    const sortable = Sortable.create(node, {
      handle: '.sortable-order-handle', ghostClass: 'interpret-rule-ghost', animation: 150,
      onEnd({ item, oldIndex, newIndex }) {
        if (oldIndex == null || newIndex == null || oldIndex === newIndex) return
        const siblings = Array.from(node.children).filter(child => child !== item)
        // Restore the pre-drag DOM order before React applies the keyed state update.
        node.insertBefore(item, siblings[oldIndex] ?? null)
        move(oldIndex, newIndex)
      },
    })
    return () => sortable.destroy()
  }, [sortableEnabled])

  function edit(change: (editor: Draft) => Draft) {
    setDraft(current => current && change(current))
  }

  function move(from: number, to: number) {
    edit(current => {
      const rows = [...current.rows]
      const [row] = rows.splice(from, 1)
      if (!row) return current
      rows.splice(to, 0, row)
      return { ...current, rows }
    })
  }

  function add() {
    const key = ++sequence.current
    edit(current => ({
      ...current,
      rows: [...current.rows, { key, rule: normalizeInterpretRuleDraft({}, current.rows.length) }],
    }))
  }

  async function submit(kind: 'save' | 'apply') {
    if (!draft || busy) return
    setWrite(kind)
    setError('')
    setStatus('')
    const previousRows = draft.rows
    const rules = normalizeInterpretRulesForSave(previousRows.map(row => row.rule))
    const settings = {
      signed_category_values: draft.signed,
      built_in_rules: Object.fromEntries(draft.builtIn.map(rule => [rule.key, rule.enabled !== false])),
    }
    function rowsFrom(saved: FreebillInterpretRule[]) {
      return saved.map((rule, index) => ({
        key: previousRows[index]?.key ?? ++sequence.current, rule: normalizeInterpretRuleDraft(rule, index),
      }))
    }
    try {
      if (kind === 'apply') {
        const result = await operations.apply(rules, settings)
        const rows = rowsFrom(result.rules ?? [])
        edit(current => ({ ...current, rows }))
        setStatus(`解释规则已应用，更新 ${result.updated.toLocaleString()} 条`)
      } else {
        const result = await operations.save(rules, settings)
        const rows = rowsFrom(result.rules ?? [])
        edit(current => ({ ...current, signed: result.settings?.signed_category_values ?? false,
          builtIn: result.built_in_rules ?? [], rows }))
        setStatus('解释规则已保存')
      }
    } catch (reason) {
      setError(ruleRequestError(reason))
    } finally {
      setWrite(null)
    }
  }

  return <FreebillDialog title="Freebill 解释规则" close={close} width={960} busy={busy} className="freebill-interpret-rule-dialog" footer={
    <footer className="interpret-dialog-footer">
      {error && draft && <span role="alert" className="interpret-rule-error">{error}</span>}
      {status && <span role="status" className="interpret-rule-status">{status}</span>}
      <button type="button" className="interpret-rule-button" disabled={busy} onClick={close}>关闭</button>
      <button type="button" className="interpret-rule-button" disabled={!draft || busy} onClick={() => void submit('save')}>
        {write === 'save' ? '保存中…' : '保存'}
      </button>
      <button type="button" className="interpret-rule-button is-primary" disabled={!draft || busy} onClick={() => void submit('apply')}>
        {write === 'apply' ? '重算中…' : '应用并重算'}
      </button>
    </footer>
  }>
    {!draft && (error ? <div className="interpret-rule-load-error">
      <span role="alert" className="interpret-rule-error">{error}</span>
      <button type="button" className="interpret-rule-button" onClick={() => { setError(''); setAttempt(count => count + 1) }}>重试</button>
    </div> : <p role="status">正在加载解释规则…</p>)}
    {draft && <fieldset className="interpret-rule-dialog-body" disabled={busy}>
      <section className="interpret-rule-section">
        <div className="interpret-section-title"><strong>统计口径</strong><span>只影响分类树的汇总值，原始金额仍按导入事实保存。</span></div>
        <label className="interpret-rule-check">
          <input type="checkbox" checked={draft.signed} onChange={event => {
            const signed = event.currentTarget.checked
            edit(current => ({ ...current, signed }))
          }} />支出按负值参与分类树净值汇总
        </label>
      </section>

      <section className="interpret-rule-section">
        <div className="interpret-section-title"><strong>内置规则</strong><span>先把导入数据解释成当前收支和类型，自定义规则会在内置规则之后继续覆盖。</span></div>
        <div className="built-in-rule-list">
          {getBuiltInRuleGroups(draft.builtIn).map(group => <div className="built-in-rule-group" key={group.nature}>
            <div className="built-in-rule-group-title">{group.nature}</div>
            {group.rules.map(rule => <div className="built-in-rule-row" key={rule.key}>
              <input type="checkbox" aria-label={rule.name} checked={rule.enabled !== false} onChange={event => {
                const enabled = event.currentTarget.checked
                edit(current => ({ ...current, builtIn: current.builtIn.map(item => item.key === rule.key ? { ...item, enabled } : item) }))
              }} />
              <strong>{rule.name}</strong><span className="built-in-rule-matcher">{rule.matcher_text}</span>
              <span className="built-in-rule-result">{getBuiltInRuleResultText(rule)}</span>
            </div>)}
          </div>)}
        </div>
      </section>

      <section className="interpret-rule-section">
        <div className="interpret-section-title"><strong>自定义规则链</strong>
          <button type="button" className="interpret-rule-button is-text" onClick={add}>+ 添加</button>
        </div>
        {!draft.rows.length && <div className="interpret-rule-empty">当前没有自定义规则。</div>}
        <div className="interpret-rule-list" ref={list}>
          {draft.rows.map(({ rule, key }, index) => <RuleEditor key={key} rule={rule} index={index}
            total={draft.rows.length} options={draft.options} move={move}
            update={patch => edit(current => ({ ...current,
              rows: current.rows.map(row => row.key === key ? { ...row, rule: { ...row.rule, ...patch } } : row),
            }))}
            remove={() => edit(current => ({ ...current, rows: current.rows.filter(row => row.key !== key) }))} />)}
        </div>
      </section>
    </fieldset>}
  </FreebillDialog>
}
