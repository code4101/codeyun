import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import api from '@/api'
import './dsPrivacyPanel.css'

interface Packet {
  session_id: string
  variables: { name: string; kind: string }[]
  handoff_prompt: string
}

interface PrivacyLifetime {
  signal: AbortSignal
  pending: boolean
}

export function DsPrivacyPanel({ signal }: { signal: AbortSignal }) {
  // The original text and resulting packet belong only to this mounted panel.
  const [source, setSource] = useState('')
  const [packet, setPacket] = useState<Packet | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState(false)
  const lifetime = useRef<PrivacyLifetime | null>(null)

  function clearDraft() {
    setSource('')
    setPacket(null)
    setError('')
    setCopied(false)
  }

  useLayoutEffect(() => {
    const controller = new AbortController()
    const scope = AbortSignal.any([signal, controller.signal])
    lifetime.current = { signal: scope, pending: false }
    const clear = () => {
      clearDraft()
      setBusy(false)
    }
    clear()
    scope.addEventListener('abort', clear, { once: true })
    return () => {
      scope.removeEventListener('abort', clear)
      lifetime.current = null
      controller.abort()
    }
  }, [signal])

  useEffect(() => {
    if (!copied) return
    const timer = window.setTimeout(() => setCopied(false), 3000)
    return () => window.clearTimeout(timer)
  }, [copied])

  async function translate() {
    const operation = lifetime.current
    if (!operation || operation.signal.aborted || operation.pending || !source.trim()) return
    operation.pending = true
    setBusy(true)
    setError('')
    setCopied(false)
    try {
      const response = await api.post<Packet>('/ai-chat/privacy/prepare', {
        text: source,
        session_id: packet?.session_id || '',
      }, { timeout: 180000, signal: operation.signal })
      if (operation.signal.aborted) return
      setPacket(response.data)
      setSource('')
    } catch {
      if (!operation.signal.aborted) setError('翻译失败，请检查官方 DS 配置和当前账号权限后重试。')
    } finally {
      operation.pending = false
      if (!operation.signal.aborted) setBusy(false)
    }
  }

  async function copy() {
    const operation = lifetime.current
    if (!operation || operation.signal.aborted || !packet) return
    try {
      await navigator.clipboard.writeText(packet.handoff_prompt)
      if (!operation.signal.aborted) {
        setError('')
        setCopied(true)
      }
    } catch {
      if (!operation.signal.aborted) {
        setCopied(false)
        setError('复制失败，请手动选择交接包内容。')
      }
    }
  }

  return <section className="ds-privacy-panel">
    <h3>隐私翻译官</h3>
    <p>由 DeepSeek 官方识别敏感数据，真实值保存在本机，下游 agent 使用变量完成任务。</p>
    <textarea rows={5} maxLength={80000}
      placeholder="输入需要交给其他 agent 的任务，可包含姓名、账号、密码等信息"
      aria-label="待脱敏任务" autoComplete="off" spellCheck={false}
      disabled={busy || signal.aborted} value={source}
      onChange={event => setSource(event.target.value)} />
    <div className="privacy-actions">
      <button type="button" className="privacy-submit" aria-busy={busy}
        disabled={busy || signal.aborted || !source.trim()} onClick={() => void translate()}>
        {packet ? '继续此任务' : '生成脱敏任务'}
      </button>
      <button type="button" disabled={busy || signal.aborted} onClick={clearDraft}>新任务</button>
      {packet && <button type="button" disabled={signal.aborted} onClick={() => void copy()}>复制交接包</button>}
    </div>
    {packet && <>
      <p>已建立 {packet.variables.length} 个变量 · {packet.session_id}</p>
      <div className="privacy-variables">
        {packet.variables.map(item => <span key={item.name}>{item.name} · {item.kind}</span>)}
      </div>
      <textarea rows={9} value={packet.handoff_prompt} readOnly aria-label="脱敏交接包" />
    </>}
    {error && <p role="alert">{error}</p>}
    {copied && createPortal(<div className="ds-privacy-feedback" role="status">
      <span aria-hidden="true">✓</span>已复制脱敏交接包
    </div>, document.body)}
  </section>
}
