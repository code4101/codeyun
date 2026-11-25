import React, { useState } from 'react'
import type { DeviceMessage, MessageStatus } from '@lingnet/deviceMessagesApi'
import { formatSize, formatTime } from '@lingnet/messageFormat'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetDeviceFileMenu } from './LingnetDeviceFileMenu'
import { useLingnetDeviceThread } from './useLingnetDeviceThread'
import './lingnetDeviceMessages.css'

const statusLabel: Record<MessageStatus, string> = {
  sending: '发送中', sent: '已送达', receiving: '接收中', received: '已收到', failed: '失败', cancelled: '已取消',
}

function Progress({ loaded, size, label }: { loaded: number; size: number; label: string }) {
  const percent = size > 0 ? Math.max(0, Math.min(100, Math.round(loaded * 100 / size))) : 0
  return <><progress max={100} value={percent} aria-label={label} />
    <span className="muted">{percent}%</span></>
}

function FileSummary({ name, path, size }: { name: string; path?: string; size: number }) {
  return <div className="file-row"><span aria-hidden="true">📄</span>
    <span className="fname" title={path || name}>{name}</span>
    <span className="muted">{size > 0 ? formatSize(size) : ''}</span>
  </div>
}

function Message({ row, rate, cancel, download, reveal }: {
  row: DeviceMessage; rate?: number
  cancel: (id: string) => void; download: (row: DeviceMessage) => void; reveal: (id: string) => void
}) {
  const done = row.status === 'received' || row.status === 'sent'
  const moving = row.status === 'sending' || row.status === 'receiving'
  const name = row.direction === 'out' ? '我' : row.peer_name || row.sender.display_name || '对方'
  return <div className={`row ${row.direction}`}><article className={`bubble ${row.kind} ${row.status}`}>
    <div className="head"><span>{name}</span><span>{formatTime(row.created_at)}</span>
      {!done && <span className="state">{statusLabel[row.status]}</span>}</div>
    {row.kind === 'text' ? <div className="text">{row.text}</div> : <>
      <FileSummary name={row.file_name} size={row.file_size} path={row.file_path} />
      {row.text && <div className="note">{row.text}</div>}
      {moving && <div className="progress">
        <Progress loaded={row.done_bytes} size={row.file_size} label={row.file_name} />
        {!!rate && <span className="muted">{formatSize(rate)}/s</span>}
        <button className="link danger" type="button" onClick={() => cancel(row.id)}>取消</button>
      </div>}
      {done && row.file_path && <div className="ops">
        <button className="link" type="button" onClick={() => download(row)}>下载</button>
        <button className="link" type="button" onClick={() => reveal(row.id)}>在文件夹中显示</button>
      </div>}
    </>}
    {row.error && <div className="error">{row.error}</div>}
  </article></div>
}

export default function LingnetDeviceMessages({ api, signal, peer }: {
  api: LingnetHostApi; signal: AbortSignal; peer: string
}) {
  const thread = useLingnetDeviceThread(api, signal, peer)
  const [draft, setDraft] = useState('')
  const [dragging, setDragging] = useState(false)
  const { conversation, speed, reachable } = thread
  const outdated = reachable && conversation && !['error', 'unknown'].includes(conversation.status)
    && !conversation.capabilities.includes('messages')

  async function send() {
    const submitted = draft
    if (await thread.sendText(submitted.trim())) setDraft(value => value === submitted ? '' : value)
  }

  return <section className="lingnet-device-thread" aria-label="设备消息" data-dragging={dragging}
    onDragOver={event => {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      setDragging(reachable)
    }} onDragLeave={event => {
      if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) setDragging(false)
    }} onDrop={event => {
      event.preventDefault()
      setDragging(false)
      void thread.sendFiles(Array.from(event.dataTransfer.files))
    }}>
    {conversation && <header>
      <strong>{conversation.name}</strong>
      {speed && <>
        <span className="muted speed-short">{speed.rtt_ms.min}ms</span>
        <span className="muted speed">延迟 {speed.rtt_ms.min}ms · 下行 {speed.download_mbps.single} / {speed.download_mbps.parallel} Mbps（单流 / {speed.streams.download} 路）· 上行 {speed.upload_mbps.single} / {speed.upload_mbps.parallel} Mbps（单流 / {speed.streams.upload} 路）</span>
      </>}
      {reachable && <button className="link speed-button" type="button" disabled={thread.testing}
        onClick={() => void thread.runSpeedtest()}>{thread.testing ? '测速中' : '测速'}</button>}
    </header>}
    {outdated && <div className="notice">对方的灵网版本较旧，还不支持消息与文件，需要先更新对方。</div>}
    {thread.issue && <div className="notice" role="alert">{thread.issue}</div>}
    <div ref={thread.stream} className="stream">
      <div ref={thread.contents} className="stream-messages">
        {thread.messages.map(row => <Message key={row.id} row={row} rate={thread.rates[row.id]}
          cancel={thread.cancel} download={thread.download} reveal={thread.reveal} />)}
        {thread.uploads.map(upload => <div key={`upload-${upload.id}`} className="row out">
          <article className="bubble file sending">
            <FileSummary name={upload.name} size={upload.size} />
            <div className="progress">
              <Progress loaded={upload.loaded} size={upload.size} label={upload.name} />
              <span className="muted">读入本机</span>
            </div>
          </article>
        </div>)}
        {conversation && !thread.messages.length && !thread.uploads.length && <p className="welcome">
          给 <strong>{conversation.name}</strong> 发消息或文件（可拖入、粘贴），也可以从对方取回文件。
        </p>}
      </div>
    </div>
    {conversation && <footer>
      <textarea rows={1} aria-label="消息内容" value={draft} disabled={!reachable}
        placeholder={reachable ? '消息（Enter 发送，Shift+Enter 换行）' : '对方不在本机的设备名录里，无法回复'}
        onChange={event => setDraft(event.target.value)} onKeyDown={event => {
          if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || event.keyCode === 229) return
          event.preventDefault()
          void send()
        }} onPaste={event => {
          const files = Array.from(event.clipboardData.files)
          if (!files.length || !reachable) return
          event.preventDefault()
          void thread.sendFiles(files)
        }} />
      <LingnetDeviceFileMenu reachable={reachable} peerName={conversation.name} sendFiles={thread.sendFiles} sendPath={thread.sendPath} />
      <button type="button" className="primary" disabled={!reachable || !draft.trim() || thread.sending}
        onClick={() => void send()}>{thread.sending ? '发送中' : '发送'}</button>
    </footer>}
  </section>
}
