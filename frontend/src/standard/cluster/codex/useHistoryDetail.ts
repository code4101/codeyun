import { useEffect, useMemo, useState } from 'react'
import {
  fetchCodexThreadDetailForEntry, fetchCodexThreadMessageImagesForEntry,
  type CodexThreadDetailResponse, type CodexThreadMessage, type CodexThreadMessageImage,
} from '@/api/codexSessions'
import type { AccountSession } from '@/features/account/accountSession'
import { threadKey, type HistoryThread } from './historyIndex'
import { buildMessageSummaryItems, extractErrorMessage, hasMessageImagePlaceholder } from './historyMessageModel'

export type HistoryImageRead = { loading: true } | { images: CodexThreadMessageImage[] } | { error: string }
type Read = { signal: AbortSignal; requestedImages: Set<number> }
interface DetailState {
  key: string
  read?: Read
  data?: CodexThreadDetailResponse
  loading: boolean
  error: string
  seq: number | null
  processOpen: boolean
  images: Partial<Record<number, HistoryImageRead>>
}

const empty: DetailState = { key: '', loading: false, error: '', seq: null, processOpen: false, images: {} }

export function useHistoryDetail(selected: HistoryThread | null, account: AccountSession) {
  const key = selected ? threadKey(selected) : ''
  const [state, setState] = useState<DetailState>(empty)

  useEffect(() => {
    if (!selected) { setState(empty); return }
    const request = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) request.abort() })
    const { signal } = request
    const read: Read = { signal, requestedImages: new Set() }
    const { source_entry_id: device, source_root_dir: root, id } = selected

    setState(previous => ({ ...(previous.key === key ? previous : empty), key, read, loading: true, error: '', images: {} }))
    void fetchCodexThreadDetailForEntry(device, id, root, signal).then(data => {
      if (signal.aborted) return
      const summary = buildMessageSummaryItems(data.messages)
      setState(previous => {
        if (previous.read !== read) return previous
        const seq = summary.find(item => item.displayMessage.seq === previous.seq)?.displayMessage.seq ?? summary[0]?.displayMessage.seq ?? null
        return { ...previous, data, loading: false, processOpen: false, seq }
      })
    }).catch(error => {
      if (!signal.aborted) setState(previous => previous.read === read
        ? { ...empty, key, read, error: extractErrorMessage(error, '读取会话详情失败') } : previous)
    })
    return () => { stop(); request.abort() }
  }, [selected, key, account])

  const view = state.key === key ? state : { ...empty, loading: Boolean(selected) }
  const summary = useMemo(() => buildMessageSummaryItems(view.data?.messages ?? []), [view.data])
  const current = summary.find(item => item.displayMessage.seq === view.seq) ?? summary[0] ?? null
  const { read, processOpen, loading } = view
  useEffect(() => {
    if (!selected || !current || !read || read.signal.aborted || loading) return
    const { source_entry_id: device, source_root_dir: root, id } = selected
    const messages = [current.displayMessage, ...(processOpen ? current.processMessages : [])]
    const setImage = (seq: number, value: HistoryImageRead) => {
      if (!read.signal.aborted) setState(previous => previous.read === read
        ? { ...previous, images: { ...previous.images, [seq]: value } } : previous)
    }
    for (const message of messages) {
      if (!hasMessageImagePlaceholder(message) || read.requestedImages.has(message.seq)) continue
      read.requestedImages.add(message.seq)
      setImage(message.seq, { loading: true })
      void fetchCodexThreadMessageImagesForEntry(device, id, message.seq, root, read.signal).then(payload => {
        setImage(message.seq, { images: payload.images ?? [] })
      }).catch(error => {
        read.requestedImages.delete(message.seq)
        setImage(message.seq, { error: extractErrorMessage(error, '读取图片失败') })
      })
    }
  }, [selected, current, processOpen, read, loading])

  return {
    data: view.data, loading, error: view.error, summary, current, processOpen,
    image: (message: CodexThreadMessage) => view.images[message.seq],
    select(seq: number) {
      setState(previous => previous.seq === seq ? previous : { ...previous, seq, processOpen: false })
    },
    setProcessOpen(value: boolean) {
      setState(previous => previous.processOpen === value ? previous : { ...previous, processOpen: value })
    },
  }
}
