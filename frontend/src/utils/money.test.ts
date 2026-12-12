import assert from 'node:assert/strict'
import test from 'node:test'
import { formatUsd } from './money.ts'

test('negative balances put the sign before the currency symbol and keep cents', () => {
  assert.equal(formatUsd(-1.74225834), '-$1.74')
  assert.equal(formatUsd(-0.5), '-$0.50')
})

test('non-negative balances keep the compact whole-dollar convention', () => {
  assert.equal(formatUsd(198.9), '$198')
  assert.equal(formatUsd(0), '$0')
  assert.equal(formatUsd(12000), '$1.2万')
})

test('non-finite balances render as unavailable instead of a fake number', () => {
  assert.equal(formatUsd(Number.NaN), '—')
})
