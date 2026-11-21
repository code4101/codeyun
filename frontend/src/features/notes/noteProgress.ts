export const NOTE_COMPLETION_PROGRESS_EXPR_FIELD = '__completion_progress_expr';

/** Compact help for the editor; see the note-progress user guide for examples. */
export const NOTE_PROGRESS_HELP = [
  '1. 下拉可选笔记、想法、待办，选中即替换原值；双击可编辑原值。',
  '2. 留空也是笔记；-0 是想法（左边虚线）；0 是待办（左边实线）。',
  '3. 支持 60%、0.6、3/5 等表达式，平时显示整数百分比。正值画实线，负值表示未确认，画虚线。',
  '4. 超过 100%：从底边沿右边、上边延伸，画满即止。',
  '5. 单独输入 x 或在末尾加 x：废弃并加删除线；例如 3/5x 保留进度。乘法用 *。',
].join('\n');

type GenericCustomFieldTuple = [string, string, unknown];

export const isNoteSystemCustomFieldKey = (key: unknown) => typeof key === 'string' && key.startsWith('__');

export const normalizeCompletionProgressExpr = (value: unknown) => {
  if (value == null) return '';
  return String(value).trim();
};

class ProgressExpressionParser {
  private readonly text: string;
  private index = 0;

  constructor(text: string) {
    this.text = text;
  }

  parse() {
    const value = this.parseExpression();
    this.skipWhitespace();
    if (this.index < this.text.length) throw new Error('Unexpected token');
    return value;
  }

  private parseExpression(): number {
    let value = this.parseTerm();
    while (true) {
      this.skipWhitespace();
      if (this.consume('+')) {
        value += this.parseTerm();
        continue;
      }
      if (this.consume('-')) {
        value -= this.parseTerm();
        continue;
      }
      return value;
    }
  }

  private parseTerm(): number {
    let value = this.parseFactor();
    while (true) {
      this.skipWhitespace();
      if (this.consume('*')) {
        value *= this.parseFactor();
        continue;
      }
      if (this.consume('/')) {
        const divisor = this.parseFactor();
        if (divisor === 0) throw new Error('Division by zero');
        value /= divisor;
        continue;
      }
      return value;
    }
  }

  private parseFactor(): number {
    this.skipWhitespace();

    if (this.consume('+')) return this.parseFactor();
    if (this.consume('-')) return -this.parseFactor();

    if (this.consume('(')) {
      const value = this.parseExpression();
      this.skipWhitespace();
      if (!this.consume(')')) throw new Error('Missing closing parenthesis');
      return this.parsePercentSuffix(value);
    }

    const value = this.parseNumber();
    return this.parsePercentSuffix(value);
  }

  private parsePercentSuffix(value: number) {
    this.skipWhitespace();
    if (this.consume('%')) return value / 100;
    return value;
  }

  private parseNumber(): number {
    this.skipWhitespace();
    const start = this.index;

    while (this.index < this.text.length && /[0-9.]/.test(this.text[this.index]!)) {
      this.index += 1;
    }

    if (start === this.index) throw new Error('Number expected');

    if (this.index < this.text.length && /[eE]/.test(this.text[this.index]!)) {
      const exponentStart = this.index;
      this.index += 1;
      if (this.index < this.text.length && /[+-]/.test(this.text[this.index]!)) {
        this.index += 1;
      }
      const digitStart = this.index;
      while (this.index < this.text.length && /[0-9]/.test(this.text[this.index]!)) {
        this.index += 1;
      }
      if (digitStart === this.index) {
        this.index = exponentStart;
      }
    }

    const parsed = Number(this.text.slice(start, this.index));
    if (!Number.isFinite(parsed)) throw new Error('Invalid number');
    return parsed;
  }

  private skipWhitespace() {
    while (this.index < this.text.length && /\s/.test(this.text[this.index]!)) {
      this.index += 1;
    }
  }

  private consume(token: string) {
    if (this.text.startsWith(token, this.index)) {
      this.index += token.length;
      return true;
    }
    return false;
  }
}

export type NoteProgress = {
  kind: 'note' | 'idea' | 'todo' | 'ratio' | 'invalid';
  ratio: number | null;
  discarded: boolean;
};

export const NOTE_PROGRESS_PRESETS = [
  { value: 'note', label: '笔记' }, { value: 'idea', label: '想法' }, { value: 'todo', label: '待办' },
] as const;

export const NOTE_PROGRESS_STATES = [
  ...NOTE_PROGRESS_PRESETS, { value: 'ratio', label: '有进度' }, { value: 'discarded', label: '废弃' },
] as const;

const progressAliases = new Map<string, typeof NOTE_PROGRESS_PRESETS[number]['value']>([
  ['', 'note'], ['-0', 'idea'], ['0', 'todo'],
  ...NOTE_PROGRESS_PRESETS.map(({ label, value }) => [label, value] as const),
]);
const progressPercent = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 0 });

export function formatNoteProgress(value: unknown, progress = parseNoteProgress(value)): string {
  if (progress.ratio !== null) return progressPercent.format(progress.ratio === 0 ? 0 : progress.ratio);
  return NOTE_PROGRESS_PRESETS.find(preset => preset.value === progress.kind)?.label
    ?? normalizeCompletionProgressExpr(value);
}

/** The expression remains authoritative: arithmetic zero never becomes a marker. */
export function parseNoteProgress(value: unknown): NoteProgress {
  const text = normalizeCompletionProgressExpr(value);
  const discarded = /x$/i.test(text);
  const expr = discarded ? text.slice(0, -1).trimEnd() : text;
  const kind = progressAliases.get(expr);
  if (kind) return { kind, ratio: null, discarded };
  try {
    const ratio = new ProgressExpressionParser(expr).parse();
    if (Number.isFinite(ratio)) return { kind: 'ratio', ratio, discarded };
  } catch { /* Invalid arithmetic is rejected by the editor. */ }
  return { kind: 'invalid', ratio: null, discarded: false };
}

export const evaluateCompletionProgressExpr = (value: unknown) => parseNoteProgress(value).ratio;

const toCustomFieldTuples = (customFields: unknown): GenericCustomFieldTuple[] => {
  if (Array.isArray(customFields)) {
    return customFields.flatMap(item => {
      if (Array.isArray(item) && item.length >= 3 && typeof item[0] === 'string') {
        return [[item[0], String(item[1] ?? 'string'), item[2]] as GenericCustomFieldTuple];
      }
      if (item && typeof item === 'object' && typeof (item as any).key === 'string') {
        return [[(item as any).key, String((item as any).type ?? 'string'), (item as any).value] as GenericCustomFieldTuple];
      }
      return [];
    });
  }

  if (customFields && typeof customFields === 'object') {
    return Object.entries(customFields as Record<string, unknown>).map(([key, value]) => {
      const type = typeof value === 'boolean' ? 'boolean' : typeof value === 'number' ? 'number' : 'string';
      return [key, type, value] as GenericCustomFieldTuple;
    });
  }

  return [];
};

export const getCompletionProgressExprFromCustomFields = (customFields: unknown) => {
  const match = toCustomFieldTuples(customFields).find(([key]) => key === NOTE_COMPLETION_PROGRESS_EXPR_FIELD);
  return normalizeCompletionProgressExpr(match?.[2]);
};

export const upsertCompletionProgressExprInCustomFields = (
  customFields: unknown,
  expr: unknown
): GenericCustomFieldTuple[] => {
  const normalizedExpr = normalizeCompletionProgressExpr(expr);
  const nextFields = toCustomFieldTuples(customFields).filter(([key]) => key !== NOTE_COMPLETION_PROGRESS_EXPR_FIELD);
  if (normalizedExpr) nextFields.push([NOTE_COMPLETION_PROGRESS_EXPR_FIELD, 'string', normalizedExpr]);
  return nextFields;
};

export const mergeEditableCustomFieldsWithSystemFields = (
  sourceCustomFields: unknown,
  editableCustomFields: unknown,
  completionProgressExpr: unknown,
): GenericCustomFieldTuple[] => {
  const systemFields = toCustomFieldTuples(sourceCustomFields).filter(
    ([key]) => isNoteSystemCustomFieldKey(key) && key !== NOTE_COMPLETION_PROGRESS_EXPR_FIELD,
  );
  const userFields = toCustomFieldTuples(editableCustomFields).filter(
    ([key]) => !isNoteSystemCustomFieldKey(key),
  );
  return upsertCompletionProgressExprInCustomFields(
    [...systemFields, ...userFields],
    completionProgressExpr,
  );
};

export const stripNoteSystemCustomFields = (customFields: unknown): GenericCustomFieldTuple[] => (
  toCustomFieldTuples(customFields).filter(([key]) => !isNoteSystemCustomFieldKey(key))
);
