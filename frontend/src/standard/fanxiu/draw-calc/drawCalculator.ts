export interface DrawRule {
  maxDraws?: number
  step?: number
  reward?: number
}

export interface DrawSettings {
  initialDrawsStr: string
  rules: DrawRule[]
}

export const DRAW_STORAGE_KEY = 'fanxiu_draw_calculator_data'

export function defaultDrawSettings(): DrawSettings {
  return {
    initialDrawsStr: '192',
    rules: [
      { maxDraws: 200, step: 20, reward: 4 },
      { maxDraws: 600, step: 40, reward: 6 },
      { maxDraws: 1400, step: 80, reward: 8 },
    ],
  }
}

export function loadDrawSettings(storage: Pick<Storage, 'getItem'>): DrawSettings {
  const defaults = defaultDrawSettings()
  try {
    const raw = storage.getItem(DRAW_STORAGE_KEY)
    if (!raw) return defaults
    const saved = JSON.parse(raw) as Partial<DrawSettings>
    return {
      initialDrawsStr: typeof saved.initialDrawsStr === 'string' && saved.initialDrawsStr ? saved.initialDrawsStr : defaults.initialDrawsStr,
      rules: Array.isArray(saved.rules) ? saved.rules.filter(rule => rule && typeof rule === 'object') : defaults.rules,
    }
  } catch {
    return defaults
  }
}

// Preserve the arithmetic operators and flooring used by the original input.
export function parseInitialDraws(input: string): number {
  const tokens = input.replace(/[^0-9+\-*/().\s]/g, '')
    .match(/\d+(?:\.\d*)?|\.\d+|\*\*|\+\+|--|\S/g) ?? []
  let cursor = 0

  function primary(): number {
    const token = tokens[cursor++]
    if (token === '(') {
      const value = expression()
      if (tokens[cursor++] !== ')') throw new Error('Missing closing parenthesis')
      return value
    }
    if (!token || !/^[\d.]+$/.test(token)) throw new Error('Number expected')
    // The old evaluator accepted legacy octal integer literals in non-strict code.
    return /^0[0-7]+$/.test(token) ? Number.parseInt(token, 8) : Number(token)
  }

  function unary(): number {
    const token = tokens[cursor]
    if (token !== '+' && token !== '-') return primary()
    cursor += 1
    const value = unary()
    return token === '-' ? -value : value
  }

  function power(): number {
    if (tokens[cursor] === '+' || tokens[cursor] === '-') return unary()
    const value = primary()
    if (tokens[cursor] !== '**') return value
    cursor += 1
    return value ** power()
  }

  function term(): number {
    let value = power()
    while (tokens[cursor] === '*' || tokens[cursor] === '/') {
      const operator = tokens[cursor++]
      const operand = power()
      value = operator === '*' ? value * operand : value / operand
    }
    return value
  }

  function expression(): number {
    let value = term()
    while (tokens[cursor] === '+' || tokens[cursor] === '-') {
      const operator = tokens[cursor++]
      const operand = term()
      value = operator === '+' ? value + operand : value - operand
    }
    return value
  }

  try {
    const value = expression()
    return cursor === tokens.length && !Number.isNaN(value) ? Math.floor(value) : 0
  } catch {
    return 0
  }
}

export function calculateDraws(initialDraws: number, rules: DrawRule[]) {
  const orderedRules = [...rules].sort((a, b) => Number(a.maxDraws) - Number(b.maxDraws))
  const limit = 10000
  const logs: { step: number; msg: string; stock: number }[] = []
  let stock = initialDraws
  let totalDraws = 0
  let totalFree = 0
  while (stock > 0 && totalDraws < limit) {
    stock -= 1
    totalDraws += 1
    const rule = orderedRules.find(({ maxDraws }) => totalDraws <= Number(maxDraws))
    if (rule && totalDraws % Number(rule.step) === 0) {
      stock += Number(rule.reward)
      totalFree += Number(rule.reward)
      logs.push({ step: totalDraws, msg: `触发规则[每${rule.step}送${rule.reward}]`, stock })
    }
  }
  return { totalDraws, totalFree, logs, reachedLimit: totalDraws >= limit }
}
