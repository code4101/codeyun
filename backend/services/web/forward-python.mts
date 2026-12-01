import { request, type ClientRequest, type IncomingHttpHeaders, type IncomingMessage, type OutgoingHttpHeaders,
  type ServerResponse } from 'node:http'
import { isIP } from 'node:net'
import { pipeline, Transform } from 'node:stream'
import type { Duplex } from 'node:stream'

const hopHeaders = new Set([
  'connection', 'keep-alive', 'proxy-connection', 'proxy-authenticate', 'proxy-authorization',
  'te', 'trailer', 'transfer-encoding', 'upgrade', 'forwarded', 'x-real-ip',
  'x-codeyun-web-runtime', 'x-codeyun-web-revision',
])

function forwardedHeaders(headers: IncomingHttpHeaders): OutgoingHttpHeaders {
  const nominated = new Set(headers.connection?.toLowerCase().split(',').map(value => value.trim()))
  return Object.fromEntries(Object.entries(headers).filter(([name, value]) =>
    value !== undefined && !hopHeaders.has(name) && !nominated.has(name) && !name.startsWith('x-forwarded-'),
  ))
}

function upstreamHeaders(headers: IncomingHttpHeaders, fromIngress: boolean) {
  const result = forwardedHeaders(headers)
  if (fromIngress) {
    // Nginx overwrites the scheme and appends the actual peer to X-Forwarded-For.
    const scheme = headers['x-forwarded-proto']
    const peer = String(headers['x-forwarded-for'] || '').split(',').at(-1)?.trim()
    if (scheme === 'http' || scheme === 'https') result['x-forwarded-proto'] = scheme
    if (peer && isIP(peer)) result['x-forwarded-for'] = peer
  }
  return result
}

function writeUpgradeReply(socket: Duplex, reply: IncomingMessage, headers: OutgoingHttpHeaders) {
  const lines = [`HTTP/1.1 ${reply.statusCode} ${reply.statusMessage || ''}`]
  for (const [name, values] of Object.entries(headers)) {
    for (const value of [values].flat()) lines.push(`${name}: ${value}`)
  }
  socket.write(lines.join('\r\n') + '\r\n\r\n')
}

export type JsonObjectProjection = {
  mediaType: string
  prefix: string
  nativeHeader: string
}

type BufferedProjection = {
  mediaType: string
  nativeHeader: string
  maxBytes: number
  loopbackOnly?: boolean
  preserveCacheControl?: boolean
}

export type JsonBodyProjection = BufferedProjection & {
  outputMediaType?: never
  transform(body: unknown): unknown
}

export type BinaryBodyProjection = BufferedProjection & {
  outputMediaType: string
  transform(body: unknown): Buffer
}

export type JsonProjection = JsonObjectProjection | JsonBodyProjection | BinaryBodyProjection

function publicProjectionHeaders(headers: OutgoingHttpHeaders, projection: JsonProjection): OutgoingHttpHeaders {
  // Node receives lower-case names. Drop replaced fields before writeHead so
  // the private media type and the public content type cannot both be sent.
  for (const name of ['content-type', 'content-length', 'content-encoding', 'etag', 'last-modified']) {
    delete headers[name]
  }
  if (!('transform' in projection && projection.preserveCacheControl)) headers['cache-control'] = 'private, no-store'
  return {
    ...headers, 'Content-Type': 'transform' in projection ? (projection.outputMediaType ?? 'application/json') : 'application/json',
    [projection.nativeHeader]: 'typescript',
  }
}

async function projectJsonBody(reply: IncomingMessage, outgoing: ServerResponse, projection: JsonBodyProjection | BinaryBodyProjection,
  headers: OutgoingHttpHeaders, runtimeHeaders: OutgoingHttpHeaders) {
  try {
    let bytes = 0
    const chunks: Buffer[] = []
    for await (const chunk of reply) {
      bytes += chunk.length
      if (bytes > projection.maxBytes) throw new Error('Oversize upstream projection')
      chunks.push(chunk)
    }
    if (outgoing.destroyed) return
    const input: unknown = JSON.parse(Buffer.concat(chunks, bytes).toString('utf8'))
    const body = projection.outputMediaType !== undefined
      ? projection.transform(input)
      : Buffer.from(JSON.stringify(projection.transform(input)))
    outgoing.writeHead(200, { ...publicProjectionHeaders(headers, projection), 'Content-Length': body.length })
    outgoing.end(body)
  } catch {
    if (outgoing.destroyed || outgoing.headersSent) return
    outgoing.writeHead(502, { ...runtimeHeaders, 'Cache-Control': 'no-store' })
    outgoing.end()
  }
}

/** Prepend static members to a compact JSON object streamed by an authenticated upstream. */
function projectJson(reply: IncomingMessage, outgoing: ServerResponse, projection: JsonObjectProjection,
  headers: OutgoingHttpHeaders) {
  outgoing.writeHead(200, publicProjectionHeaders(headers, projection))
  let first = true
  const stream = new Transform({
    transform(chunk: Buffer, _encoding, done) {
      if (!first) { done(null, chunk); return }
      first = false
      if (chunk[0] !== 0x7b) { done(new Error('Expected an upstream JSON object')); return }
      this.push(projection.prefix)
      done(null, chunk.subarray(1))
    },
  })
  pipeline(reply, stream, outgoing, () => {})
}

/** A single attempt to the fixed loopback upstream. Python owns authorization and application responses. */
export function createPythonForwarder(port: number, runtimeHeaders: OutgoingHttpHeaders) {
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid Python gateway port')
  const upstream = { hostname: '127.0.0.1', port }
  const webSockets = new Set<Duplex>()

  function relayHttp(incoming: IncomingMessage, outgoing: ServerResponse, fromIngress = false,
    projection?: JsonProjection) {
    const local = projection && 'transform' in projection && projection.loopbackOnly
    const headers = upstreamHeaders(incoming.headers, fromIngress && !local)
    if (local) headers.host = `${upstream.hostname}:${upstream.port}`
    if (projection) {
      headers.accept = projection.mediaType
      headers['accept-encoding'] = 'identity'
    }
    // A restart briefly closes the loopback port. Replay bodyless reads within the
    // ingress deadline instead of turning a few seconds of rollout into an empty 502.
    const replayable = (incoming.method === 'GET' || incoming.method === 'HEAD' || incoming.method === 'OPTIONS')
      && incoming.headers['content-length'] === undefined && incoming.headers['transfer-encoding'] === undefined
    const deadline = Date.now() + 4_000
    let relay: ClientRequest | undefined
    let timer: NodeJS.Timeout | undefined
    let retry: NodeJS.Timeout | undefined
    function stop() {
      clearTimeout(timer)
      clearTimeout(retry)
      if (!outgoing.writableFinished) relay?.destroy()
    }
    outgoing.once('close', stop)
    incoming.once('error', stop)
    function attempt() {
      const current = request({ ...upstream, method: incoming.method, path: incoming.url, headers })
      relay = current
      // The public default location already enforces its established upload and response deadlines.
      timer = fromIngress ? undefined : setTimeout(() => current.destroy(new Error('Python gateway header timeout')), 10_000)
      current.once('error', () => {
        clearTimeout(timer)
        if (outgoing.destroyed) return
        if (replayable && !outgoing.headersSent && Date.now() < deadline) {
          retry = setTimeout(attempt, 200)
          return
        }
        if (outgoing.headersSent) outgoing.destroy()
        else {
          outgoing.writeHead(502, { ...runtimeHeaders, 'Cache-Control': 'no-store' })
          outgoing.end()
        }
      })
      current.once('response', reply => {
        clearTimeout(timer)
        if (outgoing.destroyed) { reply.destroy(); return }
        const headers = { ...forwardedHeaders(reply.headers), ...runtimeHeaders }
        if (projection && reply.statusCode === 200
          && reply.headers['content-type']?.split(';', 1)[0] === projection.mediaType) {
          if (reply.headers['content-encoding'] && reply.headers['content-encoding'] !== 'identity') {
            reply.resume()
            outgoing.writeHead(502, { ...runtimeHeaders, 'Cache-Control': 'no-store' })
            outgoing.end()
            return
          }
          if ('transform' in projection) void projectJsonBody(reply, outgoing, projection, headers, runtimeHeaders)
          else projectJson(reply, outgoing, projection, headers)
          return
        }
        outgoing.writeHead(reply.statusCode ?? 502, headers)
        pipeline(reply, outgoing, () => {})
      })
      if (replayable) current.end()
      else incoming.pipe(current)
    }
    attempt()
  }

  function relayWebSocket(incoming: IncomingMessage, client: Duplex, head: Buffer, fromIngress = false) {
    const relay = request({ ...upstream, method: 'GET', path: incoming.url, agent: false, headers: {
      ...upstreamHeaders(incoming.headers, fromIngress), Connection: 'Upgrade', Upgrade: 'websocket',
    } })
    const timer = setTimeout(() => relay.destroy(new Error('Python WebSocket handshake timeout')), 10_000)
    let peer: Duplex | undefined
    webSockets.add(client)
    client.once('error', () => client.destroy())
    client.once('close', () => {
      webSockets.delete(client)
      clearTimeout(timer)
      if (peer) peer.destroy()
      else relay.destroy()
    })
    relay.once('error', () => {
      clearTimeout(timer)
      if (!client.destroyed) client.end('HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\nContent-Length: 0\r\n\r\n')
    })
    relay.once('response', reply => {
      clearTimeout(timer)
      if (client.destroyed) { reply.destroy(); return }
      writeUpgradeReply(client, reply, { ...forwardedHeaders(reply.headers), ...runtimeHeaders, Connection: 'close' })
      pipeline(reply, client, () => {})
    })
    relay.once('upgrade', (reply, socket, upstreamHead) => {
      clearTimeout(timer)
      if (client.destroyed || reply.headers.upgrade?.toLowerCase() !== 'websocket') {
        socket.destroy()
        client.destroy()
        return
      }
      peer = socket
      socket.once('error', () => socket.destroy())
      socket.once('close', () => { if (!socket.readableEnded) client.destroy() })
      writeUpgradeReply(client, reply, {
        ...forwardedHeaders(reply.headers), ...runtimeHeaders, Connection: 'Upgrade', Upgrade: 'websocket',
      })
      if (head.length) peer.write(head)
      if (upstreamHead.length) client.write(upstreamHead)
      client.pipe(peer).pipe(client)
    })
    relay.end()
  }

  function closeWebSockets() {
    // Upgraded sockets are outside HTTP server.close and otherwise keep an old worker alive.
    for (const socket of webSockets) socket.destroy()
  }

  return { relayHttp, relayWebSocket, closeWebSockets }
}
