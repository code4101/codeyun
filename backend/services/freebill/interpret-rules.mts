import { readFileSync } from 'node:fs'
import type { JsonObjectProjection } from '../web/forward-python.mts'

export const freebillInterpretRulesPath = '/api/freebill/interpret-rules'

export function createFreebillInterpretRuleProjection(): JsonObjectProjection {
  const file = new URL('../../core/freebill/interpret_rule_catalog.json', import.meta.url)
  const { fields, operators, directions, natures } = JSON.parse(readFileSync(file, 'utf8'))
  if (![fields, operators, directions, natures].every(value => Array.isArray(value) && value.length)) {
    throw new Error('Invalid Freebill interpretation catalog')
  }
  return {
    mediaType: 'application/vnd.codeyun.freebill-interpret-state+json',
    prefix: JSON.stringify({ fields, operators, directions, natures }).slice(0, -1) + ',',
    nativeHeader: 'X-CodeYun-Freebill-Interpret-Rules',
  }
}
