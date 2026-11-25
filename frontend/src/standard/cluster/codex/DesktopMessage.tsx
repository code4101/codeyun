import React, { useEffect, useMemo, useRef, useState } from 'react'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import type { DesktopAttachment, DesktopItem } from './desktopWorkbenchModel'

export function DesktopMessage({ item }: { item: DesktopItem }) {
  const raw = item.text || item.content?.filter(part => part.type === 'text').map(part => part.text).join('\n') || ''
  // Keep displaying older desktop responses that predate the normalized displayText field.
  const body = item.displayText ?? raw.match(/^\s*# Files mentioned by the user:[\s\S]*?^## My request:\s*\n([\s\S]*)$/m)?.[1] ?? raw
  const user = item.type === 'userMessage'
  const html = useMemo(() => user ? '' : DOMPurify.sanitize(marked.parse(body, { async: false })), [body, user])
  const lightbox = useRef<HTMLDialogElement>(null)
  const [preview, setPreview] = useState<DesktopAttachment>()
  const [copied, setCopied] = useState(false)

  useEffect(() => {
    if (preview && lightbox.current && !lightbox.current.open) lightbox.current.showModal()
  }, [preview])

  async function copy() {
    try { await navigator.clipboard.writeText(body); setCopied(true) }
    catch { setCopied(false) }
  }

  return <article className={`codex-workbench-message ${user ? 'user' : 'assistant'}${item.phase === 'commentary' ? ' commentary' : ''}`}>
    {Boolean(item.attachments?.length) && <div className="attachments">
      {item.attachments?.map((attachment, index) => <button type="button" key={`${attachment.name}:${index}`}
        className={`attachment${attachment.imageUrl ? '' : ' file-card'}`} title={attachment.name}
        aria-label={`查看附件 ${attachment.name}`} disabled={!attachment.imageUrl} onClick={() => setPreview(attachment)}>
        {attachment.imageUrl ? <img src={attachment.imageUrl} alt={attachment.name} loading="lazy" /> : <span>▧ {attachment.name}</span>}
      </button>)}
    </div>}
    {body && <div className="message-body">
      {user ? <div className="user-text">{body}</div> : <div className="prose" dangerouslySetInnerHTML={{ __html: html }} />}
    </div>}
    <div className="message-actions">
      {body && <button type="button" aria-label={copied ? '已复制消息' : '复制消息'} onClick={() => void copy()}>{copied ? '✓ 已复制' : '复制'}</button>}
      {user && raw !== body && <details className="raw-source"><summary>原始消息</summary><pre>{raw}</pre></details>}
    </div>
    <dialog className="lightbox" ref={lightbox} onClose={() => setPreview(undefined)}
      onClick={event => { if (event.target === event.currentTarget) lightbox.current?.close() }}>
      <header><span>{preview?.name}</span><button type="button" aria-label="关闭图片预览" onClick={() => lightbox.current?.close()}>×</button></header>
      {preview?.imageUrl && <img src={preview.imageUrl} alt={preview.name} />}
    </dialog>
  </article>
}
