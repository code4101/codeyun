import React, { useEffect, useRef, useState } from 'react'
import { downloadOfflineBook, type OfflineDownloadTarget } from '@/features/reader/offline/download'
import {
  listOfflineBooks, offlineBookKey, formatOfflineBytes, OFFLINE_LIBRARY_URL, type OfflineBookSummary,
} from '@/features/reader/offline/store'
import { BookshelfDialog } from './BookshelfDialog'

export function OfflineBookDownload({ target, onClose }: { target: OfflineDownloadTarget; onClose: () => void }) {
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [cached, setCached] = useState<OfflineBookSummary>()
  const pending = useRef<AbortController | null>(null)
  useEffect(() => {
    let active = true
    const key = offlineBookKey(target.kind, target.id)
    void listOfflineBooks().then(books => {
      if (active && !pending.current) setCached(books.find(book => book.key === key))
    }).catch(() => {})
    return () => {
      active = false
      const request = pending.current
      pending.current = null
      request?.abort()
    }
  }, [target.kind, target.id])

  async function start() {
    if (pending.current) return
    const request = new AbortController()
    pending.current = request
    setBusy(true)
    setError('')
    setStatus('')
    try {
      const book = await downloadOfflineBook(target, message => {
        if (pending.current === request) setStatus(message)
      }, request.signal)
      if (pending.current !== request) return
      setCached(book)
      setStatus('整本书已保存，可开启飞行模式阅读')
    } catch (cause) {
      if (pending.current !== request) return
      setError(request.signal.aborted ? '下载已取消，原有离线副本保留'
        : cause instanceof Error ? cause.message : '下载失败，请重试')
      setStatus('')
    } finally {
      if (pending.current === request) {
        pending.current = null
        setBusy(false)
      }
    }
  }
  return <BookshelfDialog title="下载供离线阅读" width={460} busy={busy} onClose={onClose} actions={<>
    <a href={OFFLINE_LIBRARY_URL} target="_blank" rel="noopener">打开离线书架</a>
    {busy ? <button type="button" onClick={() => pending.current?.abort()}>取消下载</button>
      : <button type="button" className="primary" onClick={() => void start()}>{cached ? '更新整本缓存' : '下载整本书'}</button>}
  </>}>
    <p>保存整本正文、图片、目录及已有批注。全部下载完成后，飞行模式下可从离线书架重新打开。</p>
    {cached && <p>{cached.title} · {formatOfflineBytes(cached.bytes)} · {new Date(cached.downloadedAt).toLocaleString()}</p>}
    {status && <p role="status">{status}</p>}
    {error && <p role="alert">{error}</p>}
  </BookshelfDialog>
}
