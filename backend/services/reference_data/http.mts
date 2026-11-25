import { closeSync, fstatSync, openSync, readFileSync } from 'node:fs'
import type { IncomingMessage, OutgoingHttpHeaders, ServerResponse } from 'node:http'
import { isSnapshot, project } from './exchange_rates.mts'

type SendJson = (response: ServerResponse, status: number, body: unknown, headers?: OutgoingHttpHeaders) => void
type CacheConfig = { path: string; refreshSeconds: number; retrySeconds: number }

export const exchangeRatesPath = '/api/exchange-rates'
const basePattern = /^[A-Za-z]{3}$/
const projectionHeaders = { 'X-CodeYun-Exchange-Rates-Projection': 'typescript' }
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true })

function readCache(path: string): unknown {
  // Inspect and read the same file even if Python replaces the cache between system calls.
  const file = openSync(path, 'r')
  try {
    const stat = fstatSync(file)
    if (!stat.isFile() || stat.size > 128_000) throw new Error('Invalid exchange-rate cache file')
    return JSON.parse(decoder.decode(readFileSync(file)), (_key: string, value: unknown, context?: { source: string }) => {
      if (typeof value === 'number' && (!Number.isFinite(value)
        || (!Number.isSafeInteger(value) && /^-?\d+$/.test(context?.source ?? '')))) {
        throw new Error('Exchange-rate cache number cannot be represented')
      }
      return value
    })
  } finally {
    closeSync(file)
  }
}

/** Serve the shared cache when Python has no refresh to schedule. A 503 triggers gateway replay through FastAPI. */
export function createExchangeRatesHandler({ path, refreshSeconds, retrySeconds }: CacheConfig) {
  return (request: IncomingMessage, response: ServerResponse, decodedPath: string, sendJson: SendJson): boolean => {
    if (decodedPath !== exchangeRatesPath) return false
    if (request.method !== 'GET') {
      sendJson(response, 405, { detail: 'Method Not Allowed' }, { Allow: 'GET' })
      return true
    }

    const target = request.url ?? ''
    const queryStart = target.indexOf('?')
    const params = new URLSearchParams(queryStart < 0 ? '' : target.slice(queryStart))
    const base = params.getAll('base').at(-1) ?? 'USD'
    if (base.length !== 3 || !basePattern.test(base)) {
      sendJson(response, 422, { detail: [{
        type: 'string_pattern_mismatch', loc: ['query', 'base'], msg: `String should match pattern '${basePattern.source}'`,
        input: base, ctx: { pattern: basePattern.source },
      }] })
      return true
    }

    try {
      const snapshot = readCache(path)
      if (!isSnapshot(snapshot) || typeof snapshot.updated_at !== 'number') throw new Error('Invalid exchange-rate snapshot')
      const lastAttempt = Object.hasOwn(snapshot, 'last_attempt_at') ? snapshot.last_attempt_at : 0
      if (typeof lastAttempt !== 'number') throw new Error('Invalid exchange-rate retry timestamp')
      const checked_at = Date.now() / 1000
      const next_update_at = snapshot.updated_at + refreshSeconds
      if (checked_at >= Math.max(next_update_at, lastAttempt + retrySeconds)) {
        sendJson(response, 503, { detail: '参考汇率待更新' })
        return true
      }

      const result = project({ base: base.toUpperCase(), snapshot, checked_at, next_update_at })
      if (result.status === 200 && !Object.values(result.body.rates).every(Number.isFinite)) {
        throw new Error('Exchange-rate projection is not finite')
      }
      sendJson(response, result.status, result.body, result.status === 200 ? projectionHeaders : undefined)
    } catch {
      if (!response.destroyed && !response.headersSent) sendJson(response, 503, { detail: '参考汇率尚未采集' })
    }
    return true
  }
}
