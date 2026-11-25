import React, { useEffect, useRef, useState } from 'react'
import type { Peer } from '@lingnet/deviceApi'
import { formatStamp } from '@lingnet/chat/time'
import type { DeviceAction } from './LingnetDeviceSettings'
import type { LingnetHostApi } from './lingnetHostApi'

const statuses: Record<string, [string, string]> = {
  available: ['在线', 'success'], degraded: ['降级', 'warning'], disabled: ['未开启接待', 'info'],
  error: ['连不上', 'danger'], unknown: ['未检查', 'info'],
}
const aiLabels: Record<string, string> = { 'claude-code': 'Claude Code', cc: 'Claude Code', codex: 'Codex' }
type Edit = { kind: 'import'; text: string } | { kind: 'edit'; id: string; name: string; url: string; token: string }

export function DeviceStatus({ value }: { value: string }) {
  const [label, tone] = statuses[value] ?? [value, 'info']
  return <span className="device-status" data-tone={tone}>{label}</span>
}

function looksLikeConfig(text: string) {
  if (/^https?:\/\/\S+#\S+$/.test(text)) return true
  try {
    const value = JSON.parse(text)
    return Boolean(value?.url && value?.token)
  } catch { return false }
}

export function DevicePeers({ api, signal, active, peers, setPeers, busy, run, problem, clearNotice }: {
  api: LingnetHostApi
  signal: AbortSignal
  active: boolean
  peers: Peer[]
  setPeers: React.Dispatch<React.SetStateAction<Peer[]>>
  busy: string
  run: DeviceAction
  problem: string
  clearNotice: () => void
}) {
  const [edit, setEdit] = useState<Edit>()
  const [showSecret, setShowSecret] = useState(false)
  const modal = useRef<HTMLDialogElement>(null)
  const visible = useRef(active)
  visible.current = active
  const open = Boolean(active && edit)
  useEffect(() => {
    const element = modal.current
    if (open && element && !element.open) element.showModal()
    if (!open && element?.open) element.close()
  }, [open])
  useEffect(() => {
    if (active) return
    setEdit(undefined)
    setShowSecret(false)
  }, [active])

  function close() {
    setEdit(undefined)
    setShowSecret(false)
  }

  function upsert(updated: Peer) {
    setPeers(previous => previous.some(peer => peer.id === updated.id)
      ? previous.map(peer => peer.id === updated.id ? updated : peer) : [...previous, updated])
  }

  function importPeer(text: string) {
    void run('import', async () => {
      const updated = await api.importConfig(text)
      upsert(updated)
      close()
      return updated.status === 'error' ? `已导入「${updated.name}」，但暂时连不上：${updated.error ?? '未知错误'}`
        : `已导入并连接「${updated.name}」`
    })
  }

  async function add() {
    clearNotice()
    let text = ''
    try { text = (await navigator.clipboard.readText()).trim() } catch { /* The browser may deny clipboard access. */ }
    if (signal.aborted || !visible.current) return
    if (looksLikeConfig(text)) importPeer(text)
    else setEdit({ kind: 'import', text: '' })
  }

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (busy || !edit) return
    if (edit.kind === 'import') {
      if (edit.text.trim()) importPeer(edit.text.trim())
      return
    }
    if (!edit.url.trim() || !edit.token) return
    void run('edit', async () => {
      const updated = await api.updatePeer(edit.id, { url: edit.url, token: edit.token, name: edit.name })
      upsert(updated)
      close()
      return updated.status === 'error' ? `已保存，但暂时连不上：${updated.error ?? '未知错误'}` : `已连接 ${updated.name}`
    })
  }

  function detach(peer: Peer) {
    if (!window.confirm(`断开与「${peer.name}」的连接？只删除本机保存的地址和令牌。`)) return
    void run('detach', async () => {
      await api.deletePeer(peer.id)
      setPeers(previous => previous.filter(item => item.id !== peer.id))
      return `已断开「${peer.name}」`
    })
  }

  return <section className="device-card" aria-label="已连接的设备">
    <header>
      <h3>已连接的设备</h3>
      <button type="button" className="device-primary" disabled={!!busy} onClick={() => void add()}>添加设备</button>
      <button type="button" disabled={!!busy} onClick={() => void run('copy', async () => {
        const payload = await api.exportConfig()
        signal.throwIfAborted()
        if (visible.current) {
          await navigator.clipboard.writeText(JSON.stringify(payload, null, 2))
          return '已复制本机配置（含令牌，只发给自己的设备）'
        }
      })}>复制本机配置</button>
    </header>
    {peers.length ? <ul className="device-peers">{peers.map(peer => {
      const provider = peer.manifest?.configured_provider
      return <li key={peer.id}>
        <button type="button" className="device-check" title={peer.error || (peer.checked_at ? `检查于 ${formatStamp(peer.checked_at * 1000)}` : '未检查')}
          aria-label={`检查 ${peer.name} 连通性`} disabled={!!busy}
          onClick={() => void run(peer.id, async () => {
            const updated = await api.checkPeer(peer.id)
            upsert(updated)
            if (updated.status === 'error') throw new Error(updated.error || '连不上')
          })}>{busy === peer.id ? '检查中' : <DeviceStatus value={peer.status} />}</button>
        <strong>{peer.name}</strong>
        <span className="device-muted">{provider ? aiLabels[provider] ?? provider : '-'}</span>
        <span className="device-peer-url" title={peer.url}>{peer.url}</span>
        <div className="device-line">
          <button type="button" disabled={!!busy} onClick={() => {
            clearNotice()
            setEdit({ kind: 'edit', id: peer.id, name: peer.name, url: peer.url, token: peer.token })
          }}>编辑</button>
          <button type="button" disabled={!!busy} onClick={() => detach(peer)}>断开</button>
        </div>
      </li>
    })}</ul> : <p className="device-muted">还没有连接其他设备。</p>}
    <dialog className="device-dialog" ref={modal} aria-label={edit?.kind === 'edit' ? '编辑设备' : '添加设备'}
      onCancel={event => { event.preventDefault(); if (!busy) close() }}>
      {edit && <form onSubmit={submit}>
        <h3>{edit.kind === 'edit' ? '编辑设备' : '添加设备'}</h3>
        {problem && <p role="alert">{problem}</p>}
        <fieldset disabled={!!busy}>
          {edit.kind === 'import' ? <label>粘贴设备配置<textarea rows={6} value={edit.text} autoFocus
            placeholder="粘贴复制的配置，或输入 地址#令牌"
            onChange={event => setEdit({ ...edit, text: event.target.value })} /></label> : <>
            <label>地址<input value={edit.url} autoFocus onChange={event => {
              const [url, token] = event.target.value.split('#', 2)
              setEdit({ ...edit, url: url.trim(), token: token?.trim() || edit.token })
            }} /></label>
            <label>令牌<input type={showSecret ? 'text' : 'password'} autoComplete="off" value={edit.token}
              onChange={event => setEdit({ ...edit, token: event.target.value })} /></label>
            <button type="button" onClick={() => setShowSecret(value => !value)}>{showSecret ? '隐藏令牌' : '显示令牌'}</button>
            <label>名称<input value={edit.name} placeholder="留空用对方的名称"
              onChange={event => setEdit({ ...edit, name: event.target.value })} /></label>
          </>}
          <footer>
            <button type="button" onClick={close}>取消</button>
            <button type="submit" className="device-primary" disabled={edit.kind === 'import' ? !edit.text.trim() : !edit.url || !edit.token}>
              {edit.kind === 'import' ? '添加并检查连通' : '保存并检查连通'}
            </button>
          </footer>
        </fieldset>
      </form>}
    </dialog>
  </section>
}
