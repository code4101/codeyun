import React, { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import {
  createClusterServiceToken, deleteClusterServiceToken, fetchClusterServiceTokens,
  revealClusterServiceToken, updateClusterServiceToken,
  type ServiceAccessToken, type ServiceTokenCreatePayload,
} from '@/api/services'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'

type MaskedToken = Omit<ServiceAccessToken, 'plaintext_value'>
const tokenKinds: { title: string; payload: ServiceTokenCreatePayload }[] = [
  { title: '新增 Token', payload: {} },
  { title: '新增短信上传 Token', payload: {
    label: '小米短信上传', scopes: ['mobile.sms:upload'], notes: 'Android 短信采集 App 上传专用 Token',
  } },
  { title: '新增密件写入 Token', payload: {
    label: '密件写入', scopes: ['sealed-docs:write'], notes: '写入密件、生成取件码；不能读取正文',
  } },
]

function masked({ plaintext_value: _plaintext, ...row }: ServiceAccessToken): MaskedToken {
  return row
}

export function ServiceTokens({ entryId, showTemplates = true }: { entryId: string; showTemplates?: boolean }) {
  const read = useCallback(async (signal: AbortSignal) => {
    const rows = await fetchClusterServiceTokens(entryId, signal)
    return rows.map(masked)
  }, [entryId])
  const tokens = useCatalogResource(read)
  return <section className="services-panel" aria-label="服务 Token">
    <h2>Token</h2>
    {tokens.loading && <p role="status">正在读取 Token</p>}
    {tokens.error && <p role="alert">{tokens.error}{' '}<button type="button" onClick={tokens.retry}>重试</button></p>}
    {tokens.data && <TokenControls entryId={entryId} initial={tokens.data} showTemplates={showTemplates} />}
  </section>
}

function TokenControls({ entryId, initial, showTemplates }: { entryId: string; initial: MaskedToken[]; showTemplates: boolean }) {
  const [tokens, setTokens] = useState(initial)
  const [plaintexts, setPlaintexts] = useState<ReadonlyMap<string, string>>(() => new Map())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const active = useRef<AbortController | null>(null)
  useLayoutEffect(() => () => active.current?.abort(), [])

  // This component is scoped to one device and administrator session.
  async function run<T>(request: (signal: AbortSignal) => Promise<T>, apply: (result: T) => void) {
    if (active.current) return
    const controller = new AbortController()
    active.current = controller
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await request(controller.signal)
      if (!controller.signal.aborted) apply(result)
    } catch (failure) {
      if (!controller.signal.aborted) setError(errorMessage(failure))
    } finally {
      active.current = null
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  function display(id: string, value?: string) {
    setPlaintexts(current => {
      const next = new Map(current)
      if (value) next.set(id, value)
      else next.delete(id)
      return next
    })
  }

  function create(payload: ServiceTokenCreatePayload) {
    return run(signal => createClusterServiceToken(entryId, payload, signal), row => {
      const newToken = masked(row)
      setTokens(current => [...current, newToken])
      if (payload.scopes?.length) display(row.id, row.plaintext_value)
      setNotice('已新增服务 Token')
    })
  }

  function toggle(token: MaskedToken) {
    return run(signal => updateClusterServiceToken(entryId, token.id, { enabled: !token.enabled }, signal), row => {
      const updated = masked(row)
      setTokens(current => current.map(item => item.id === updated.id ? updated : item))
    })
  }

  function reveal(token: MaskedToken) {
    return run(signal => revealClusterServiceToken(entryId, token.id, signal), row => {
      if (!row.plaintext_value) throw new Error('该 Token 没有可显示的明文')
      display(token.id, row.plaintext_value)
    })
  }

  function remove(token: MaskedToken) {
    if (active.current || !window.confirm('将删除这个服务 Token，外部调用会立即失效。')) return
    return run(signal => deleteClusterServiceToken(entryId, token.id, signal), () => {
      setTokens(current => current.filter(item => item.id !== token.id))
      display(token.id)
      setNotice('已删除服务 Token')
    })
  }

  return <>
    <div className="services-heading services-token-toolbar">
      <span>{tokens.length} 个，{tokens.filter(item => item.enabled).length} 启用</span>
      <div className="services-actions">
        {(showTemplates ? tokenKinds : tokenKinds.slice(0, 1)).map(({ title, payload }) => <button key={title} type="button" disabled={busy}
          onClick={() => void create(payload)}>{title}</button>)}
      </div>
    </div>
    {error && <p role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {tokens.length > 0 ? <CatalogViewport className="services-token-list" label="Token 列表">
      <ul>
        {tokens.map(token => {
          const plaintext = plaintexts.get(token.id)
          return <li key={token.id} className="services-token">
            <div className="services-token-info">
              <strong>{token.label || '服务 Token'}</strong>
              <code>{plaintext || token.masked_value}</code>
              <small>调用 {token.call_count} · {token.last_used_at ? new Date(token.last_used_at * 1000).toLocaleString() : '未使用'}</small>
            </div>
            <div className="services-actions">
              <label className="services-toggle">
                <input type="checkbox" checked={token.enabled} disabled={busy}
                  onChange={() => void toggle(token)} />启用
              </label>
              <button type="button" disabled={busy && !plaintext}
                onClick={() => plaintext ? display(token.id) : void reveal(token)}>
                {plaintext ? '隐藏明文' : '查看明文'}
              </button>
              <button type="button" className="services-remove" disabled={busy}
                onClick={() => void remove(token)}>删除 Token</button>
            </div>
          </li>
        })}
      </ul>
    </CatalogViewport> : <p>暂无服务 Token</p>}
  </>
}
