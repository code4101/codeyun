import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { Conversation, DeviceMessage, SpeedTest } from '@lingnet/deviceMessagesApi'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'

interface Upload { id: number; name: string; size: number; loaded: number }
const transferring = (message: DeviceMessage) => message.status === 'sending' || message.status === 'receiving'

/** One mount follows one device. The host signal owns all requests across account changes. */
export function useLingnetDeviceThread(api: LingnetHostApi, signal: AbortSignal, peer: string) {
  const [conversation, setConversation] = useState<Conversation>()
  const [messages, setMessages] = useState<DeviceMessage[]>([])
  const [uploads, setUploads] = useState<Upload[]>([])
  const [rates, setRates] = useState<Record<string, number>>({})
  const [issue, setIssue] = useState('')
  const [speed, setSpeed] = useState<SpeedTest>()
  const [testing, setTesting] = useState(false)
  const [sending, setSending] = useState(false)
  const stream = useRef<HTMLDivElement>(null)
  const contents = useRef<HTMLDivElement>(null)
  const lifetime = useRef<AbortController | undefined>(undefined)
  const polls = useRef({ conversations: 0, messages: 0 })
  const latest = useRef<DeviceMessage[]>([])
  const samples = useRef(new Map<string, { bytes: number; time: number }>())
  const nextUploadId = useRef(0)
  const scrollNext = useRef(false)
  const reading = useRef(false)
  const sendingText = useRef(false)
  const testingSpeed = useRef(false)
  const localUploads = useRef(0)

  const refresh = useCallback(async (life: AbortSignal, scroll = false) => {
    if (life.aborted || signal.aborted) return
    const request = ++polls.current.messages
    try {
      const rows = await api.messages(peer)
      if (life.aborted || signal.aborted || request !== polls.current.messages) return
      const el = stream.current
      const nearEnd = !el || el.scrollHeight - el.scrollTop - el.clientHeight < 80
      scrollNext.current ||= scroll || (nearEnd && rows.length !== latest.current.length)
      latest.current = rows
      const time = performance.now()
      const nextSamples = new Map<string, { bytes: number; time: number }>()
      const nextRates: Record<string, number> = {}
      for (const row of rows.filter(transferring)) {
        const previous = samples.current.get(row.id)
        if (previous && previous.time < time) nextRates[row.id] = Math.max(0, row.done_bytes - previous.bytes) * 1000 / (time - previous.time)
        nextSamples.set(row.id, { bytes: row.done_bytes, time })
      }
      samples.current = nextSamples
      setRates(nextRates)
      setMessages(rows)
      if (!reading.current && rows.some(row => row.direction === 'in' && !row.read_at && row.status === 'received')) {
        reading.current = true
        try { await api.markRead(peer) } finally { reading.current = false }
      }
    } catch (error) {
      if (scroll && !life.aborted && !signal.aborted && request === polls.current.messages) setIssue(errorMessage(error))
    }
  }, [api, peer, signal])

  useLayoutEffect(() => {
    if (!scrollNext.current || !stream.current) return
    scrollNext.current = false
    stream.current.scrollTop = stream.current.scrollHeight
  }, [messages])

  useLayoutEffect(() => {
    const box = stream.current
    const body = contents.current
    if (!box || !body) return
    // Trailing background belongs to the scrollable area only when the messages overflow.
    const resize = new ResizeObserver(() => {
      const styles = getComputedStyle(box)
      const padding = parseFloat(styles.paddingTop) + parseFloat(styles.paddingBottom)
      const overflowing = body.offsetHeight + padding > box.clientHeight + 1
      const atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 2
      box.dataset.overflow = String(overflowing)
      if (atEnd) box.scrollTop = box.scrollHeight
    })
    resize.observe(box)
    resize.observe(body)
    return () => resize.disconnect()
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    const life = controller.signal
    lifetime.current = controller
    let timer: ReturnType<typeof setTimeout>
    let checked = false
    async function readConversation(initial: boolean) {
      const request = ++polls.current.conversations
      try {
        const rows = await api.conversations()
        if (life.aborted || signal.aborted || request !== polls.current.conversations) return
        const current = rows.find(row => row.key === peer)
        setConversation(current)
        if (!checked && current?.peer_id) {
          checked = true
          void api.checkPeer(current.peer_id).then(() => {
            if (!life.aborted && !signal.aborted) void readConversation(false)
          }).catch(() => {})
        }
      } catch (error) {
        if (initial && !life.aborted && !signal.aborted) setIssue(errorMessage(error))
      }
    }
    async function tick(initial = false) {
      if (life.aborted || signal.aborted) return
      await Promise.all([refresh(life, initial), readConversation(initial)])
      if (!life.aborted && !signal.aborted) {
        timer = setTimeout(tick, localUploads.current || latest.current.some(transferring) ? 1000 : 4000)
      }
    }
    void tick(true)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [api, peer, refresh, signal])

  const reachable = Boolean(conversation?.peer_id)
  const alive = (life?: AbortSignal): life is AbortSignal => !!life && !life.aborted && !signal.aborted

  async function perform<T>(run: () => Promise<T>, done: (result: T, life: AbortSignal) => void | Promise<void>) {
    const life = lifetime.current?.signal
    if (!alive(life)) return false
    setIssue('')
    try {
      const result = await run()
      if (alive(life)) await done(result, life)
      return alive(life)
    } catch (error) {
      if (alive(life)) setIssue(errorMessage(error))
      return false
    }
  }

  async function sendText(text: string) {
    if (!text || !reachable || sendingText.current) return false
    sendingText.current = true
    setSending(true)
    try {
      return await perform(() => api.sendText(peer, text), async (message, life) => {
        if (message.status === 'failed') setIssue(`发送失败：${message.error}`)
        await refresh(life, true)
      })
    } finally {
      sendingText.current = false
      if (alive(lifetime.current?.signal)) setSending(false)
    }
  }

  async function sendFiles(files: File[]) {
    const life = lifetime.current?.signal
    if (!reachable || !alive(life) || !files.length) return
    setIssue('')
    localUploads.current++
    try {
      for (const file of files) {
        if (signal.aborted) break
        const id = ++nextUploadId.current
        if (alive(life)) setUploads(rows => [...rows, { id, name: file.name, size: file.size, loaded: 0 }])
        try {
          const uploaded = await api.uploadLocal(file, loaded => {
            if (alive(life)) setUploads(rows => rows.map(row => row.id === id ? { ...row, loaded } : row))
          })
          // Keep the recipient captured when the files were picked, even if another thread is open now.
          await api.sendFile(peer, uploaded.path)
        } catch (error) {
          if (alive(life)) setIssue(`${file.name}：${errorMessage(error)}`)
        } finally {
          if (alive(life)) setUploads(rows => rows.filter(row => row.id !== id))
        }
        if (alive(life)) await refresh(life, true)
      }
    } finally { localUploads.current-- }
  }

  async function runSpeedtest() {
    if (!reachable || testingSpeed.current) return
    testingSpeed.current = true
    setTesting(true)
    setSpeed(undefined)
    try { await perform(() => api.speedtest(peer), result => setSpeed(result)) }
    finally {
      testingSpeed.current = false
      if (alive(lifetime.current?.signal)) setTesting(false)
    }
  }

  return {
    conversation, messages, uploads, rates, issue, stream, contents, speed, testing, sending, reachable,
    sendText, sendFiles, runSpeedtest,
    sendPath: (path: string, local: boolean) => reachable && perform(
      () => local ? api.sendFile(peer, path) : api.fetchFile(peer, path), (_, life) => refresh(life, true)),
    cancel: (id: string) => perform(() => api.cancelTransfer(id), (_, life) => refresh(life)),
    download: (row: DeviceMessage) => perform(() => api.downloadFile(row.id, row.file_name), () => {}),
    reveal: (id: string) => perform(() => api.revealFile(id), () => {}),
  }
}
