export interface PasswordOptions {
  useLower: boolean
  useUpper: boolean
  useNumbers: boolean
  useSpecial: boolean
  specialChars: string
  excludeEnabled: boolean
  excludeChars: string
}

export const lengthRange = { min: 4, max: 128 }
export const countRange = { min: 1, max: 50 }

export function passwordAlphabet(options: PasswordOptions): string[] {
  let characters = ''
  if (options.useLower) characters += 'abcdefghijklmnopqrstuvwxyz'
  if (options.useUpper) characters += 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
  if (options.useNumbers) characters += '0123456789'
  if (options.useSpecial) characters += options.specialChars
  const excluded = new Set(options.excludeEnabled ? options.excludeChars : '')
  return [...new Set(characters)].filter(character => !excluded.has(character))
}

export function generatePasswords(alphabet: readonly string[], length: number, count: number): string[] {
  if (!alphabet.length) throw new RangeError('请至少保留一个可用字符。')
  if (!Number.isInteger(length) || length < lengthRange.min || length > lengthRange.max
    || !Number.isInteger(count) || count < countRange.min || count > countRange.max) {
    throw new RangeError('请检查密码长度和数量。')
  }

  const range = 2 ** 32
  // Discard the incomplete bucket so each distinct character is equally likely.
  const limit = range - range % alphabet.length
  const words = new Uint32Array(128)
  let offset = words.length
  return Array.from({ length: count }, () => {
    let password = ''
    for (let index = 0; index < length;) {
      if (offset === words.length) {
        globalThis.crypto.getRandomValues(words)
        offset = 0
      }
      const random = words[offset++]!
      if (random >= limit) continue
      password += alphabet[random % alphabet.length]
      index += 1
    }
    return password
  })
}

export interface HistoryEntry {
  password: string
  date: string
}

// Keep the original format so existing local history remains readable.
export const historyKey = 'password_history'
export const historyLimit = 1000

export function readPasswordHistory(storage: Storage): HistoryEntry[] {
  try {
    const data: unknown = JSON.parse(storage.getItem(historyKey) ?? '[]')
    if (!Array.isArray(data)) return []
    return data.filter((item): item is HistoryEntry =>
      typeof item?.password === 'string' && typeof item?.date === 'string',
    ).slice(0, historyLimit)
  } catch {
    return []
  }
}
