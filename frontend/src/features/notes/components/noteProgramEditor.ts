import {
  cloneNoteProgramChannel,
  createAbsoluteTimePoint,
  createNoteProgramRule,
  createRelativeTimePoint,
  normalizeNoteProgramChannel,
  type NoteProgramMatcher,
  type NoteProgramChannel,
  type NoteProgramRule,
  type NoteTimePointBoundary,
  type NoteTimePointExpr,
  type NoteTimePointUnit
} from '@/api/noteRepository';
import { NOTE_PROGRESS_STATES } from '@/features/notes/noteProgress';

export type RuleTemplateValue =
  | 'all'
  | 'title_match'
  | 'full_text'
  | 'id'
  | 'primary_category'
  | 'note_form'
  | 'progress_state'
  | 'start_at'
  | 'updated_at'
  | 'weight'
  | 'private_level';

type RelativePresetValue =
  | 'today'
  | 'yesterday'
  | 'tomorrow'
  | 'this_week'
  | 'last_week'
  | 'this_month'
  | 'last_month'
  | 'this_year'
  | 'last_year'
  | 'custom_relative';

type TimePointEditorValue = 'absolute' | RelativePresetValue;

export const getRuleTemplates = (enableFullText: boolean): Array<{ value: RuleTemplateValue; label: string }> => [
  { value: 'all', label: '全部节点' },
  { value: 'title_match', label: '标题匹配' },
  ...(enableFullText ? [{ value: 'full_text' as const, label: '全文检索' }] : []),
  { value: 'primary_category', label: '分类匹配' },
  { value: 'note_form', label: '形态匹配' },
  { value: 'progress_state', label: '进度状态' },
  { value: 'private_level', label: '私密值' },
  { value: 'start_at', label: '起始时间' },
  { value: 'updated_at', label: '更新时间' },
  { value: 'weight', label: '权重比较' },
  { value: 'id', label: '指定节点 ID' }
];


const relativePresetOptions: Array<{ value: RelativePresetValue; label: string }> = [
  { value: 'this_week', label: '本周' },
  { value: 'last_week', label: '上周' },
  { value: 'this_month', label: '本月' },
  { value: 'last_month', label: '上月' },
  { value: 'this_year', label: '今年' },
  { value: 'last_year', label: '去年' },
  { value: 'custom_relative', label: '自定义相对时间' }
];

export const timePointEditorOptions: Array<{ value: TimePointEditorValue; label: string }> = [
  { value: 'absolute', label: '绝对时间' },
  ...relativePresetOptions
];

const isPrivateLevelRule = (rule: NoteProgramRule) => rule.matcher.kind === 'field' && rule.matcher.field === 'private_level';

const applyPrivateLevelConveniencePreset = (rule: NoteProgramRule) => {
  if (!isPrivateLevelRule(rule)) return;
  rule.matcher.op = rule.action === 'exclude' ? 'gte' : 'lte';
  rule.matcher.value = rule.action === 'exclude' ? 1 : 0;
  rule.matcher.values = [];
  rule.matcher.time_value = null;
  rule.matcher.time_values = [];
};

const createRuleFromTemplate = (template: RuleTemplateValue): NoteProgramRule => {
  switch (template) {
    case 'all':
      return createNoteProgramRule('include', 'all');
    case 'title_match':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'title',
          op: 'eq',
          value: ''
        }
      };
    case 'full_text':
      return {
        action: 'include',
        matcher: {
          kind: 'full_text_contains',
          value: ''
        }
      };
    case 'id':
      return {
        action: 'include',
        matcher: {
          kind: 'id',
          ids: []
        }
      };
    case 'primary_category':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'primary_category',
          op: 'eq',
          value: ''
        }
      };
    case 'note_form':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'note_form',
          op: 'eq',
          value: ''
        }
      };
    case 'progress_state':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'progress_state',
          op: 'eq',
          value: ''
        }
      };
    case 'start_at':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'start_at',
          op: 'between',
          time_values: [createAbsoluteTimePoint(), createAbsoluteTimePoint()]
        }
      };
    case 'updated_at':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'updated_at',
          op: 'between',
          time_values: [createAbsoluteTimePoint(), createAbsoluteTimePoint()]
        }
      };
    case 'private_level':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'private_level',
          op: 'lte',
          value: 0
        }
      };
    case 'weight':
      return {
        action: 'include',
        matcher: {
          kind: 'field',
          field: 'weight',
          op: 'gte',
          value: 0
        }
      };
  }
};

export const getRuleTemplateValue = (rule: NoteProgramRule): RuleTemplateValue => {
  if (rule.matcher.kind === 'full_text_contains') return 'full_text';
  if (rule.matcher.kind === 'title_contains') return 'title_match';
  if (rule.matcher.kind === 'id') return 'id';
  if (rule.matcher.kind === 'all') return 'all';
  if (rule.matcher.kind === 'field') {
    if (rule.matcher.field === 'title') return 'title_match';
    if (rule.matcher.field === 'node_type' || rule.matcher.field === 'primary_category') return 'primary_category';
    if (rule.matcher.field === 'note_form') return 'note_form';
    if (rule.matcher.field === 'progress_state') return 'progress_state';
    if (rule.matcher.field === 'start_at') return 'start_at';
    if (rule.matcher.field === 'updated_at') return 'updated_at';
    if (rule.matcher.field === 'private_level') return 'private_level';
    if (rule.matcher.field === 'weight') return 'weight';
  }
  return 'title_match';
};

const normalizeMatcherField = (field: string | null | undefined) => {
  if (field === 'node_type') return 'primary_category';
  return field || 'progress_state';
};

export const getMatcherField = (rule: NoteProgramRule) => normalizeMatcherField(rule.matcher.field);

export const getFieldMode = (field: string) => {
  if (field === 'title') return 'text';
  if (field === 'start_at' || field === 'updated_at') return 'time';
  if (field === 'weight' || field === 'private_level') return 'number';
  return 'enum';
};

export const getAllowedOps = (field: string) => {
  if (field === 'title') {
    return [
      { value: 'eq', label: '等于' },
      { value: 'contains', label: '包含' },
      { value: 'not_contains', label: '不包含' },
      { value: 'regex_search', label: '正则search' }
    ];
  }
  if (field === 'start_at' || field === 'updated_at') {
    return [
      { value: 'between', label: '介于' },
      { value: 'gte', label: '晚于' },
      { value: 'lte', label: '早于' }
    ];
  }
  if (field === 'weight') {
    return [
      { value: 'gte', label: '>=' },
      { value: 'lte', label: '<=' },
      { value: 'eq', label: '=' },
      { value: 'between', label: '介于' }
    ];
  }
  if (field === 'private_level') {
    return [
      { value: 'gte', label: '>=' },
      { value: 'lte', label: '<=' },
      { value: 'eq', label: '=' },
      { value: 'between', label: '介于' }
    ];
  }
  return [
    { value: 'eq', label: '等于' },
    { value: 'neq', label: '不等于' }
  ];
};

export const getDefaultOp = (field: string) => getAllowedOps(field)[0].value;
export const getTextFieldPlaceholder = (field: string) => field === 'title' ? '输入标题文本或正则模式' : '输入文本';

const getLegacyTimeValue = (rawValue: unknown) => {
  if (typeof rawValue === 'number' && Number.isFinite(rawValue)) return rawValue;
  if (typeof rawValue === 'string') {
    const parsed = Number(rawValue);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
};

const getImplicitBoundary = (rule: NoteProgramRule, rangeIndex?: number): NoteTimePointBoundary => {
  if (rule.matcher.op === 'between') {
    return rangeIndex === 1 ? 'end' : 'start';
  }
  return rule.matcher.op === 'lte' ? 'end' : 'start';
};

const buildRelativePresetExpr = (
  preset: Exclude<RelativePresetValue, 'custom_relative'>,
  boundary: NoteTimePointBoundary
): NoteTimePointExpr => {
  switch (preset) {
    case 'today':
      return createRelativeTimePoint('day', 0, boundary);
    case 'yesterday':
      return createRelativeTimePoint('day', -1, boundary);
    case 'tomorrow':
      return createRelativeTimePoint('day', 1, boundary);
    case 'this_week':
      return createRelativeTimePoint('week', 0, boundary);
    case 'last_week':
      return createRelativeTimePoint('week', -1, boundary);
    case 'this_month':
      return createRelativeTimePoint('month', 0, boundary);
    case 'last_month':
      return createRelativeTimePoint('month', -1, boundary);
    case 'this_year':
      return createRelativeTimePoint('year', 0, boundary);
    case 'last_year':
      return createRelativeTimePoint('year', -1, boundary);
  }
};

const inferRelativePreset = (
  expr: NoteTimePointExpr,
  boundary: NoteTimePointBoundary
): RelativePresetValue => {
  if (expr.kind !== 'relative' || expr.boundary !== boundary) return 'custom_relative';

  const options: Array<[Exclude<RelativePresetValue, 'custom_relative'>, NoteTimePointUnit, number]> = [
    ['this_week', 'week', 0],
    ['last_week', 'week', -1],
    ['this_month', 'month', 0],
    ['last_month', 'month', -1],
    ['this_year', 'year', 0],
    ['last_year', 'year', -1]
  ];

  for (const [value, unit, offset] of options) {
    if (expr.unit === unit && (expr.offset || 0) === offset) return value;
  }

  return 'custom_relative';
};

const getTimeExpr = (rule: NoteProgramRule, rangeIndex?: number): NoteTimePointExpr => {
  if (rule.matcher.op === 'between') {
    const expr = typeof rangeIndex === 'number' ? rule.matcher.time_values?.[rangeIndex] : null;
    if (expr) return expr;
    const legacyValue = typeof rangeIndex === 'number' ? getLegacyTimeValue(rule.matcher.values?.[rangeIndex]) : null;
    return createAbsoluteTimePoint(legacyValue);
  }

  if (rule.matcher.time_value) return rule.matcher.time_value;
  return createAbsoluteTimePoint(getLegacyTimeValue(rule.matcher.value));
};

export const getRangeValue = (values: unknown[] | undefined, index: number) => {
  if (!Array.isArray(values)) return undefined;
  const value = values[index];
  if (value === undefined || value === null || value === '') return undefined;
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric : undefined;
};

export const getTimeExprUnit = (rule: NoteProgramRule, rangeIndex?: number): NoteTimePointUnit => getTimeExpr(rule, rangeIndex).unit || 'month';
export const getTimeExprOffset = (rule: NoteProgramRule, rangeIndex?: number) => getTimeExpr(rule, rangeIndex).offset || 0;
export const getTimeExprBoundary = (rule: NoteProgramRule, rangeIndex?: number): NoteTimePointBoundary => getTimeExpr(rule, rangeIndex).boundary || 'start';

export const getTimeExprAbsoluteValue = (rule: NoteProgramRule, rangeIndex?: number) => {
  const expr = getTimeExpr(rule, rangeIndex);
  if (expr.kind !== 'absolute') return null;
  return typeof expr.value === 'number' && Number.isFinite(expr.value) ? expr.value : null;
};

export const getTimePointEditorValue = (rule: NoteProgramRule, rangeIndex?: number): TimePointEditorValue => {
  const expr = getTimeExpr(rule, rangeIndex);
  if (expr.kind === 'absolute') return 'absolute';
  return inferRelativePreset(expr, getImplicitBoundary(rule, rangeIndex));
};

export interface NoteProgramOption { value: string; label: string }

export interface NoteProgramFields {
  categories: NoteProgramOption[];
  forms: NoteProgramOption[];
}

export function getFieldEnumOptions(field: string, fields: NoteProgramFields): readonly NoteProgramOption[] {
  if (field === 'primary_category') return fields.categories;
  if (field === 'note_form') return fields.forms;
  return NOTE_PROGRESS_STATES;
}

export const formatIdInput = (rule: NoteProgramRule) => (rule.matcher.ids || []).join(', ');
export const parseRuleIds = (text: string) => text.split(/[\s,，]+/).map(item => item.trim()).filter(Boolean);

// UI edits retain the normalized API representation, including the fixed prefix.
export function createNoteProgramEditor(
  channel: NoteProgramChannel,
  hiddenCount: number,
  onChange: (value: NoteProgramChannel) => void,
) {
  const updateChannel = (mutator: (draft: NoteProgramChannel) => void) => {
    const draft = cloneNoteProgramChannel(channel);
    draft.default = false;
    mutator(draft);
    onChange(normalizeNoteProgramChannel(draft));
  };

  const addRule = () => {
    updateChannel(draft => {
      const rule = createRuleFromTemplate('title_match');
      if (draft.rules.length > 0) {
        rule.action = 'filter';
      }
      draft.rules.push(rule);
    });
  };

  const replaceRuleTemplate = (index: number, template: RuleTemplateValue) => {
    updateChannel(draft => {
      const previousRule = draft.rules[index];
      const nextRule = createRuleFromTemplate(template);
      nextRule.action = previousRule?.action ?? nextRule.action;
      if (previousRule?.enabled === false) nextRule.enabled = false;
      applyPrivateLevelConveniencePreset(nextRule);
      draft.rules[index] = nextRule;
    });
  };

  const updateRuleAction = (index: number, action: string) => {
    patchRule(index, draft => {
      draft.action = action === 'exclude' || action === 'filter' ? action : 'include';
      applyPrivateLevelConveniencePreset(draft);
    });
  };

  const patchRule = (index: number, updater: (rule: NoteProgramRule) => void) => {
    updateChannel(draft => {
      const rule = draft.rules[index];
      if (rule) updater(rule);
    });
  };

  const setRuleEnabled = (index: number, enabled: boolean) => {
    patchRule(index, rule => { rule.enabled = enabled; });
  };

  const moveRule = (from: number, to: number) => {
    if (from === to || Math.min(from, to) < hiddenCount || Math.max(from, to) >= channel.rules.length) return;
    updateChannel(draft => {
      const [rule] = draft.rules.splice(from, 1);
      draft.rules.splice(to, 0, rule);
    });
  };

  const removeRule = (index: number) => {
    updateChannel(draft => {
      draft.rules.splice(index, 1);
    });
  };

  const patchTimeExpr = (
    index: number,
    updater: (expr: NoteTimePointExpr) => NoteTimePointExpr,
    rangeIndex?: number
  ) => {
    patchRule(index, draft => {
      if (draft.matcher.op === 'between') {
        const values = Array.isArray(draft.matcher.time_values) ? [...draft.matcher.time_values] : [];
        const current = values[rangeIndex ?? 0] ?? createAbsoluteTimePoint();
        values[rangeIndex ?? 0] = updater({ ...current });
        draft.matcher.time_values = values;
        draft.matcher.time_value = null;
      } else {
        draft.matcher.time_value = updater({ ...(draft.matcher.time_value ?? createAbsoluteTimePoint()) });
        draft.matcher.time_values = [];
      }
      draft.matcher.value = undefined;
      draft.matcher.values = [];
    });
  };

  const updateFieldOp = (index: number, op: string) => {
    patchRule(index, draft => {
      draft.matcher.op = op as NoteProgramMatcher['op'];

      if (draft.matcher.field === 'start_at' || draft.matcher.field === 'updated_at') {
        if (op === 'between') {
          const startExpr = draft.matcher.time_value ?? createRelativeTimePoint('month', 0, 'start');
          const endExpr = draft.matcher.time_values?.[1] ?? createRelativeTimePoint('month', 0, 'end');
          draft.matcher.time_values = [startExpr, endExpr];
          draft.matcher.time_value = null;
        } else {
          draft.matcher.time_value = draft.matcher.time_values?.[0] ?? draft.matcher.time_value ?? createAbsoluteTimePoint();
          draft.matcher.time_values = [];
        }
        draft.matcher.value = undefined;
        draft.matcher.values = [];
        return;
      }

      if (op === 'between') {
        const fallbackValue = draft.matcher.field === 'weight'
          ? 0
          : draft.matcher.field === 'private_level'
            ? 1
            : 0;
        const currentValue = typeof draft.matcher.value === 'number' && Number.isFinite(draft.matcher.value)
          ? draft.matcher.value
          : fallbackValue;
        draft.matcher.value = undefined;
        draft.matcher.values = [currentValue, currentValue];
        return;
      }

      if (draft.matcher.field === 'weight' || draft.matcher.field === 'private_level') {
        const fallbackValue = draft.matcher.field === 'weight' ? 0 : 1;
        draft.matcher.value = typeof draft.matcher.value === 'number' && Number.isFinite(draft.matcher.value)
          ? draft.matcher.value
          : (getRangeValue(draft.matcher.values, 0) ?? fallbackValue);
        draft.matcher.values = [];
        return;
      }

      draft.matcher.value = typeof draft.matcher.value === 'string' ? draft.matcher.value : '';
      draft.matcher.values = [];
    });
  };

  const updateNumberRange = (index: number, rangeIndex: number, value: number | undefined) => {
    patchRule(index, draft => {
      const values = Array.isArray(draft.matcher.values) ? [...draft.matcher.values] : [];
      values[rangeIndex] = value ?? 0;
      draft.matcher.values = values;
      draft.matcher.value = undefined;
    });
  };

  const updateTimePointEditorValue = (index: number, value: string, rangeIndex?: number) => {
    if (value === 'absolute') {
      patchTimeExpr(index, () => createAbsoluteTimePoint(), rangeIndex);
      return;
    }

    const boundary = getImplicitBoundary(channel.rules[index], rangeIndex);
    if (value === 'custom_relative') {
      patchTimeExpr(index, current => current.kind === 'relative' ? current : createRelativeTimePoint('month', 0, boundary), rangeIndex);
      return;
    }

    patchTimeExpr(index, () => buildRelativePresetExpr(value as Exclude<RelativePresetValue, 'custom_relative'>, boundary), rangeIndex);
  };

  const updateTimeExprAbsoluteValue = (index: number, value: unknown, rangeIndex?: number) => {
    patchTimeExpr(index, current => {
      const numericValue = typeof value === 'string' ? Number(value) : value;
      return {
        ...current,
        kind: 'absolute',
        value: typeof numericValue === 'number' && Number.isFinite(numericValue) ? numericValue : null
      };
    }, rangeIndex);
  };

  const updateTimeExprUnit = (index: number, value: string, rangeIndex?: number) => {
    patchTimeExpr(index, current => ({
      ...current,
      kind: 'relative',
      unit: value === 'day' || value === 'week' || value === 'month' || value === 'year' ? value : 'month'
    }), rangeIndex);
  };

  const updateTimeExprOffset = (index: number, value: number | undefined, rangeIndex?: number) => {
    patchTimeExpr(index, current => ({
      ...current,
      kind: 'relative',
      offset: typeof value === 'number' && Number.isFinite(value) ? value : 0
    }), rangeIndex);
  };

  const updateTimeExprBoundary = (index: number, value: string, rangeIndex?: number) => {
    patchTimeExpr(index, current => ({
      ...current,
      kind: 'relative',
      boundary: value === 'end' ? 'end' : 'start'
    }), rangeIndex);
  };

  return {
    addRule, replaceRuleTemplate, updateRuleAction, patchRule, setRuleEnabled, moveRule, removeRule,
    updateFieldOp, updateNumberRange, updateTimePointEditorValue, updateTimeExprAbsoluteValue,
    updateTimeExprUnit, updateTimeExprOffset, updateTimeExprBoundary,
  };
}
