import assert from 'node:assert/strict'
import test from 'node:test'

import {
  generatePasswords, historyKey, passwordAlphabet, readPasswordHistory,
} from '../src/standard/tools/password-generator/passwords.ts'

test('custom characters are unique Unicode characters and respect exclusions', () => {
  const alphabet = passwordAlphabet({
    useLower: false, useUpper: false, useNumbers: false, useSpecial: true,
    specialChars: 'a😀aa😎b', excludeEnabled: true, excludeChars: '😀',
  })
  assert.deepEqual(alphabet, ['a', '😎', 'b'])
})

test('generation discards biased random values and validates bounds', () => {
  assert.throws(() => generatePasswords([], 4, 1), RangeError)
  assert.throws(() => generatePasswords(['a'], 4.2, 1), RangeError)
  assert.throws(() => generatePasswords(['a'], 4, 51), RangeError)

  const original = globalThis.crypto.getRandomValues
  globalThis.crypto.getRandomValues = ((words: Uint32Array) => {
    words.set([0xffffffff, 0, 1, 2, 1])
    return words
  }) as typeof original
  try {
    assert.deepEqual(generatePasswords(['a', '😎', 'b'], 4, 1), ['a😎b😎'])
  } finally {
    globalThis.crypto.getRandomValues = original
  }
})

test('history reads the existing key and ignores malformed entries', () => {
  const original = { password: 'legacy-value', date: '2026/11/24' }
  const storage = { getItem(key: string) {
    assert.equal(key, historyKey)
    return JSON.stringify([null, {}, original])
  } } as Storage
  assert.deepEqual(readPasswordHistory(storage), [original])
})
