import React, { Fragment, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { downloadWeChatDbMedia, type WeChatDbChat, type WeChatDbMessage, type WeChatDbResourceExport } from '@/api/wechatArchive'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { copyImageToClipboard } from '@/utils/imageClipboard'
import {
  appMessageDescription, appMessageFile, appMessageKind, appMessageTitle, appMessageUrl,
  avatarText, downloadableResources, formatMessageTime, formatNumber, getErrorMessage, inlineMediaResources,
  messageContent, messageType, quoteLabel, resourceName, shouldShowAppCard, shouldShowMessageBubble,
  shouldShowQuoteMessage, shouldShowTime, typeLabel,
} from './archiveDisplay'
import { ArchiveDialog } from './ArchiveDialog'

const defaultSelf = 'wxid_m1cd4f5aahut22'

export function Avatar({ name, url, className = '' }: { name?: string | null; url?: string | null; className?: string }) {
  return <span className={`avatar ${className}`}>
    {url ? <img src={url} alt="" loading="lazy" /> : <span aria-hidden="true">{avatarText(name)}</span>}
  </span>
}

export function MessageStream({ messages, chat, device, self, loading, resources, report }: {
  messages: WeChatDbMessage[]; chat: WeChatDbChat | null; device: string; self?: string | null
  loading: boolean; resources: 'idle' | 'loading' | 'slow'; report: (message: string) => void
}) {
  const [urls, setUrls] = useState<Record<string, string>>({})
  const [preview, setPreview] = useState<WeChatDbResourceExport | null>(null)
  const [copying, setCopying] = useState(false)
  const [copyNotice, setCopyNotice] = useState<{ text: string; error?: boolean } | null>(null)
  const lifetime = useRef<AbortController | null>(null)
  useLayoutEffect(() => {
    const request = new AbortController()
    lifetime.current = request
    return () => { request.abort(); lifetime.current = null }
  }, [device])
  useLayoutEffect(() => {
    setUrls({})
    setPreview(null)
    setCopyNotice(null)
    if (!device) return
    const request = new AbortController()
    const created = new Set<string>()
    const items = new Map(messages.flatMap(row => inlineMediaResources(row)).map(item => [item.download_name, item]))
    for (const [key, item] of items) {
      void downloadWeChatDbMedia(item, device, request.signal).then(blob => {
        if (request.signal.aborted) return
        const url = URL.createObjectURL(blob)
        created.add(url)
        setUrls(previous => ({ ...previous, [key]: url }))
      }).catch(() => { /* The item remains available for an explicit download. */ })
    }
    return () => { request.abort(); created.forEach(url => URL.revokeObjectURL(url)) }
  }, [device, messages])

  useEffect(() => {
    if (!copyNotice) return
    const timer = window.setTimeout(() => setCopyNotice(null), copyNotice.error ? 8000 : 3500)
    return () => window.clearTimeout(timer)
  }, [copyNotice])

  async function download(item: WeChatDbResourceExport) {
    const signal = lifetime.current?.signal
    if (!device || !signal) return
    try {
      const blob = await downloadWeChatDbMedia(item, device, signal)
      if (signal.aborted) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = item.file_name
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 0)
    } catch (error) {
      if (!signal.aborted) report(getErrorMessage(error))
    }
  }

  async function copyPreview(item: WeChatDbResourceExport) {
    const url = urls[item.download_name]
    if (!url || copying) return
    setCopying(true)
    try {
      await copyImageToClipboard(url)
      setCopyNotice({ text: '已复制图片，可直接粘贴' })
    } catch (error) {
      setCopyNotice({ text: getErrorMessage(error), error: true })
    } finally {
      setCopying(false)
    }
  }

  return <CatalogViewport className="message-stream" label="消息记录" followBottom>
    <div aria-busy={loading}>
      {loading && <p role="status">正在读取消息…</p>}
      {resources !== 'idle' && <div role="status" className={`resource-loading ${resources === 'slow' ? 'slow' : ''}`}>
        {resources === 'slow' ? '图片资源还在解析，消息可先查看' : '正在补齐图片资源…'}
      </div>}
      {!loading && !messages.length && <div className="stream-empty">暂无消息</div>}
      {messages.map((row, index) => {
        const outgoing = row.sender_username === defaultSelf || Boolean(self && row.sender_username === self)
        const displayName = row.sender_name || row.sender_username
        const file = appMessageFile(row)
        const url = appMessageUrl(row)
        const openUrl = /^https?:\/\//i.test(url) ? url : ''
        const inlineMedia = inlineMediaResources(row)
        const attachments = downloadableResources(row)
        return <Fragment key={row.local_id}>
          {shouldShowTime(row, messages[index - 1]) && <div className="time-separator">{formatMessageTime(row.create_time)}</div>}
          <article className={`message-row ${outgoing ? 'outgoing' : ''}`}>
            {!outgoing && <Avatar name={displayName} url={row.sender_avatar_data_url} className="message-avatar" />}
            <div className="bubble-wrap">
              {!outgoing && chat?.chat_type === 'chatroom' && <div className="sender-name">{displayName}</div>}
              {shouldShowAppCard(row) && <button type="button" className={`app-message-card ${file || openUrl ? 'clickable' : ''}`}
                disabled={!file && !openUrl} onClick={() => {
                  if (file) void download(file)
                  else if (openUrl) window.open(openUrl, '_blank', 'noopener,noreferrer')
                }}>
                <strong>{appMessageTitle(row) || appMessageKind(row)}</strong>
                {appMessageDescription(row) && <span>{appMessageDescription(row)}</span>}
                <em>{appMessageKind(row)}{file ? ` · ${resourceName(file)} · ${formatNumber(file.size)}B`
                  : row.appmsg?.total_size ? ` · ${formatNumber(row.appmsg.total_size)}B` : ''}</em>
              </button>}
              {shouldShowMessageBubble(row) && <div className="message-bubble" title={typeLabel(messageType(row))}>
                {messageContent(row)}
                {shouldShowQuoteMessage(row) && quoteLabel(row) && <div className="quote-preview">{quoteLabel(row)}</div>}
              </div>}
              {inlineMedia.length > 0 && <div className="inline-media-list">{inlineMedia.map(item => {
                const previewUrl = urls[item.download_name]
                return item.kind === 'video' && previewUrl
                  ? <div key={item.download_name} className="inline-media video"><video src={previewUrl} controls preload="metadata" /></div>
                  : <button type="button" key={item.download_name} className={`inline-media ${item.kind}`} title={item.stored_path}
                    onClick={() => {
                      if (item.kind === 'image' && previewUrl) {
                        setCopyNotice(null)
                        setPreview(item)
                      } else void download(item)
                    }}>
                    {previewUrl ? <img src={previewUrl} alt={item.file_name} /> : <span>{resourceName(item)}</span>}
                  </button>
              })}</div>}
              {attachments.length > 0 && <div className="resource-actions">{attachments.map(item =>
                <button type="button" key={item.download_name} className="resource-button" title={item.stored_path}
                  onClick={() => { void download(item) }}>
                  <span>{resourceName(item)}</span><em>{formatNumber(item.size)}B</em>
                </button>)}</div>}
            </div>
            {outgoing && <span className="avatar message-avatar self" aria-label="我">我</span>}
          </article>
        </Fragment>
      })}
    </div>
    {preview && urls[preview.download_name] && <ArchiveDialog label="图片预览" className="image-preview" close={() => {
      setPreview(null)
      setCopyNotice(null)
    }}>
      <button type="button" className="image-preview-close" aria-label="关闭预览" onClick={() => {
        setPreview(null)
        setCopyNotice(null)
      }}>×</button>
      <img src={urls[preview.download_name]} alt={preview.file_name} />
      <div className="image-preview-actions">
        <button type="button" className="image-preview-copy" disabled={copying}
          onClick={() => { void copyPreview(preview) }}>{copying ? '正在复制…' : '复制图片'}</button>
        <button type="button" className="image-preview-download" onClick={() => { void download(preview) }}>下载</button>
      </div>
      {copyNotice && <div className="image-preview-status" role={copyNotice.error ? 'alert' : 'status'}
        data-error={copyNotice.error || undefined}>{copyNotice.text}</div>}
    </ArchiveDialog>}
  </CatalogViewport>
}
