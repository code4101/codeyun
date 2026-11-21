export const NOTE_COMPLETION_PROGRESS_EXPR_FIELD = '__completion_progress_expr';

/** Compact help for the editor; see the note-progress user guide for examples. */
export const NOTE_PROGRESS_HELP = [
  '1. 留空：普通笔记。',
  '2. -0：想法（左边虚线）；0：待办（左边实线）。',
  '3. 60%、0.6、3/5：已确认进度，画实线。负值表示未确认，画虚线。',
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

export const NOTE_PROGRESS_STATES = [
  { value: 'note', label: '笔记' }, { value: 'idea', label: '想法' }, { value: 'todo', label: '待办' },
  { value: 'ratio', label: '有进度' }, { value: 'discarded', label: '废弃' },
] as const;

/** The expression remains authoritative: arithmetic zero never becomes a marker. */
export function parseNoteProgress(value: unknown): NoteProgress {
  const text = normalizeCompletionProgressExpr(value);
  const discarded = /x$/i.test(text);
  const expr = discarded ? text.slice(0, -1).trimEnd() : text;
  if (!expr) return { kind: 'note', ratio: null, discarded };
  if (expr === '-0') return { kind: 'idea', ratio: null, discarded };
  if (expr === '0') return { kind: 'todo', ratio: null, discarded };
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
