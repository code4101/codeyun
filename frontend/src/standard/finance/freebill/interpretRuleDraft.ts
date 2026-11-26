import type {
  FreebillBuiltInInterpretRule,
  FreebillInterpretRule,
  FreebillInterpretRuleField,
  FreebillInterpretRuleOperator,
  FreebillInterpretRulesPayload,
  FreebillInterpretRuleSettings,
  FreebillInterpretRecomputeResult,
  FreebillStandardNature,
} from '@/api/freebill'
import { FREEBILL_TREND_NATURES } from './trendPresentation'

const DEFAULT_INTERPRET_RULE_FIELDS: FreebillInterpretRuleField[] = [
  { value: 'product_name', label: '商品', mode: 'text' },
  { value: 'remark', label: '备注', mode: 'text' },
  { value: 'counterparty', label: '交易对方', mode: 'text' },
  { value: 'type', label: '分类', mode: 'text' },
  { value: 'direction', label: '导入收支', mode: 'text' },
  { value: 'standard_direction', label: '当前收支', mode: 'text' },
  { value: 'standard_nature', label: '当前类型', mode: 'text' },
  { value: 'source', label: '来源', mode: 'text' },
  { value: 'status', label: '状态', mode: 'text' },
  { value: 'amount', label: '金额', mode: 'number' },
]
const DEFAULT_INTERPRET_RULE_OPERATORS: Array<{ value: FreebillInterpretRuleOperator; label: string }> = [
  { value: 'eq', label: '=' },
  { value: 'neq', label: '≠' },
  { value: 'contains', label: '包含' },
  { value: 'not_contains', label: '不包含' },
  { value: 'gt', label: '>' },
  { value: 'gte', label: '≥' },
  { value: 'lt', label: '<' },
  { value: 'lte', label: '≤' },
]

export function normalizeInterpretRuleDraft(rule: Partial<FreebillInterpretRule>, index: number): FreebillInterpretRule {
  return {
    id: rule.id ?? null,
    name: rule.name ?? '',
    enabled: rule.enabled ?? true,
    order_index: index,
    matcher: {
      kind: rule.matcher?.kind ?? 'field',
      field: rule.matcher?.field ?? 'product_name',
      op: rule.matcher?.op ?? 'contains',
      value: rule.matcher?.value ?? '',
      values: rule.matcher?.values ?? [],
      ignore_case: rule.matcher?.ignore_case ?? true,
    },
    set_direction: rule.set_direction ?? null,
    set_nature: rule.set_nature ?? null,
    note: rule.note ?? null,
    match_count: rule.match_count ?? 0,
  }
}

function getBuiltInRuleTargetNature(rule: FreebillBuiltInInterpretRule): FreebillStandardNature {
  const targetNature = rule.target_nature
  if (targetNature && FREEBILL_TREND_NATURES.includes(targetNature)) {
    return targetNature
  }
  const match = (rule.result_text || '').match(/类型=([^，,]+)/)
  const inferred = (match?.[1] || '').trim() as FreebillStandardNature
  return FREEBILL_TREND_NATURES.includes(inferred) ? inferred : '常规'
}

export function getBuiltInRuleResultText(rule: FreebillBuiltInInterpretRule) {
  const resultText = (rule.result_text || '')
    .replace(/类型=[^，,]+[，,]?\s*/, '')
    .replace(/[，,]\s*$/, '')
    .trim()
  return resultText || rule.result_text
}

export interface FreebillInterpretRuleOperations {
  load: () => Promise<FreebillInterpretRulesPayload>
  save: (rules: FreebillInterpretRule[], settings: FreebillInterpretRuleSettings) => Promise<FreebillInterpretRulesPayload>
  apply: (rules: FreebillInterpretRule[], settings: FreebillInterpretRuleSettings) => Promise<FreebillInterpretRecomputeResult>
}

export function resolveInterpretRuleOptions(payload: FreebillInterpretRulesPayload) {
  return {
    fields: payload.fields?.length ? payload.fields : DEFAULT_INTERPRET_RULE_FIELDS,
    operators: payload.operators?.length ? payload.operators : DEFAULT_INTERPRET_RULE_OPERATORS,
  }
}

export function getBuiltInRuleGroups(rules: FreebillBuiltInInterpretRule[]) {
  return FREEBILL_TREND_NATURES.map(nature => ({
    nature,
    rules: rules.filter(rule => getBuiltInRuleTargetNature(rule) === nature),
  })).filter(group => group.rules.length)
}

export function getInterpretRuleFieldMode(fields: FreebillInterpretRuleField[], field?: string | null) {
  return (fields.find(item => item.value === field) ?? fields[0])?.mode ?? 'text'
}

export function normalizeInterpretRulesForSave(rules: FreebillInterpretRule[]): FreebillInterpretRule[] {
  return rules.map((rule, index) => ({
    ...rule,
    name: (rule.name || '').trim(),
    order_index: index,
    matcher: {
      ...rule.matcher,
      value: rule.matcher.value ?? '',
      values: rule.matcher.values ?? [],
      ignore_case: rule.matcher.ignore_case ?? true,
    },
    set_direction: rule.set_direction || null,
    set_nature: rule.set_nature || null,
    note: rule.note || null,
  }))
}
