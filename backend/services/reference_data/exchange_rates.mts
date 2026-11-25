import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const maxBodyBytes = 256 * 1024

type Snapshot = Record<string, unknown> & { rates: Record<string, number> }

interface ProjectionInput {
  base: string
  snapshot: Snapshot
  checked_at: number
  next_update_at: number
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

export function isSnapshot(value: unknown): value is Snapshot {
  return isRecord(value) && value.base === 'USD' && isRecord(value.rates)
    && Object.values(value.rates).every(rate => typeof rate === 'number' && Number.isFinite(rate) && rate > 0)
}

function isProjectionInput(value: unknown): value is ProjectionInput {
  if (!isRecord(value) || typeof value.base !== 'string' || value.base.length !== 3 || !/^[A-Z]{3}$/.test(value.base)) {
    return false
  }
  return isSnapshot(value.snapshot)
    && Number.isFinite(value.checked_at) && Number.isFinite(value.next_update_at)
}

function roundRate(rate: number): number {
  const decimals = 12
  const fixed = rate.toFixed(decimals)
  // Exact decimal midpoints representable as binary floats are odd multiples
  // of 2^-(decimals+1). Python chooses the even decimal neighbor at those ties.
  const halfSteps = rate * 2 ** (decimals + 1)
  const last = Number(fixed.at(-1))
  if (Number.isSafeInteger(halfSteps) && halfSteps % 2 === 1 && last % 2 === 1) {
    return Number(fixed.slice(0, -1) + (last - 1))
  }
  return Number(fixed)
}

export function project({ base, snapshot, checked_at, next_update_at }: ProjectionInput) {
  const { rates } = snapshot
  if (!Object.keys(rates).length) return { status: 503, body: { detail: '参考汇率尚未采集' } } as const
  if (!Object.hasOwn(rates, base)) return { status: 404, body: { detail: `不支持的币种：${base}` } } as const
  return {
    status: 200 as const,
    body: {
      ...snapshot,
      base,
      rates: Object.fromEntries(Object.entries(rates).map(([code, rate]) => [code, roundRate(rate / rates[base])])),
      stale: checked_at >= next_update_at,
      next_update_at,
    },
  }
}

function json(response: ServerResponse, status: number, body: object) {
  response.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8' })
  response.end(JSON.stringify(body))
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = []
  let bytes = 0
  for await (const chunk of request) {
    bytes += chunk.length
    if (bytes > maxBodyBytes) throw new Error('Request body too large')
    chunks.push(chunk)
  }
  return JSON.parse(Buffer.concat(chunks).toString('utf8'))
}

function startWorker() {
  const port = Number(process.argv[2])
  if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('Specify a port between 0 and 65535')
  const server = createServer({ requestTimeout: 2_000 }, async (request, response) => {
    if (request.method === 'GET' && request.url === '/health') {
      json(response, 200, { service: 'exchange-rates', protocol: 1 })
      return
    }
    if (request.method !== 'POST' || request.url !== '/project') {
      json(response, 404, { detail: 'Unknown endpoint' })
      return
    }

    let input: unknown
    try {
      input = await readJson(request)
    } catch {
      if (!response.destroyed) json(response, 400, { detail: 'Invalid request body' })
      return
    }
    if (!isProjectionInput(input)) {
      json(response, 400, { detail: 'Invalid exchange-rate projection input' })
      return
    }
    json(response, 200, { protocol: 1, ...project(input) })
  })

  server.listen(port, '127.0.0.1', () => {
    const address = server.address()
    if (address && typeof address === 'object') console.log(JSON.stringify({ port: address.port }))
  })
  if (process.argv[3] === '--owned') {
    process.stdin.once('end', () => server.close())
    process.stdin.resume()
  }
  process.on('SIGINT', () => server.close())
  process.on('SIGTERM', () => server.close())
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) startWorker()
