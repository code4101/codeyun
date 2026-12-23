import { useEffect, useRef, useState } from 'react'
import api from '@/api'
import { studyEndpoint, videoStudyError, type Keyframe } from './studyVideoTypes'

type FramePayload = { time: number; image: string }

/** Owner-scoped keyframe catalog shared by the embedded player and the Bilibili panel. */
export function useKeyframeLibrary(id: string, enabled = true) {
  const [items, setItems] = useState<Keyframe[]>([])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)
  const lifetime = useRef<AbortController>(undefined)
  const mutation = useRef(false)
  const revision = useRef(0)
  const feedbackTimer = useRef<ReturnType<typeof setTimeout>>(undefined)
  const endpoint = `${studyEndpoint(id)}/keyframes`

  useEffect(() => {
    setItems([])
    setError('')
    if (!enabled) { lifetime.current = undefined; return }
    const request = new AbortController()
    lifetime.current = request
    const { signal } = request
    const requestedRevision = revision.current
    void api.get<{ items: Keyframe[] }>(endpoint, { signal }).then(({ data }) => {
      if (!signal.aborted && requestedRevision === revision.current) setItems(data.items || [])
    }, () => {
      if (!signal.aborted && requestedRevision === revision.current) setError('关键画面加载失败，请重试')
    })
    return () => { request.abort(); clearTimeout(feedbackTimer.current); setBusy(false) }
  }, [endpoint, enabled])

  async function write(payload: () => object | Promise<object>, isCapture: boolean): Promise<boolean> {
    const signal = lifetime.current?.signal
    if (!signal || signal.aborted || mutation.current) return false
    mutation.current = true
    setBusy(true)
    setError('')
    if (isCapture) {
      setSaved(false)
      clearTimeout(feedbackTimer.current)
    }
    try {
      const body = await payload()
      if (!signal || signal.aborted) return false
      const { data } = await api.post<{ items: Keyframe[] }>(endpoint, body, { signal })
      if (signal.aborted) return false
      revision.current += 1
      setItems(data.items || [])
      if (isCapture) {
        setSaved(true)
        feedbackTimer.current = setTimeout(() => setSaved(false), 1600)
      }
      return true
    } catch (cause) {
      if (!signal.aborted) {
        setError(cause instanceof Error && cause.name === 'SecurityError'
          ? '当前视频来源不允许截图，请切换可用的视频来源'
          : videoStudyError(cause, isCapture ? '保存失败，请重试' : '操作失败，请重试'))
      }
      return false
    } finally {
      mutation.current = false
      if (!signal.aborted) setBusy(false)
    }
  }

  function create(capture: () => FramePayload | Promise<FramePayload>) {
    return write(async () => {
      const frame = await capture()
      return { action: 'create', time: frame.time, image: frame.image }
    }, true)
  }

  function remove(frame: Keyframe) {
    return write(() => ({ action: 'delete', frame_id: frame.id, note: frame.note }), false)
  }

  return { items, busy, error, saved, create, remove }
}

/** Capture the embedded study player's current video frame into that shared catalog. */
export function useVideoKeyframes(id: string, media: HTMLVideoElement | undefined) {
  const library = useKeyframeLibrary(id)
  const [canCapture, setCanCapture] = useState(false)

  useEffect(() => {
    const update = () => setCanCapture(Boolean(media && media.readyState >= 2))
    update()
    media?.addEventListener('loadeddata', update)
    media?.addEventListener('emptied', update)
    return () => {
      media?.removeEventListener('loadeddata', update)
      media?.removeEventListener('emptied', update)
    }
  }, [media])

  async function save() {
    if (!media || media.readyState < 2 || media.videoWidth <= 0) return
    await library.create(() => {
      const canvas = document.createElement('canvas')
      const ratio = Math.min(1, 1280 / media.videoWidth)
      canvas.width = Math.round(media.videoWidth * ratio)
      canvas.height = Math.round(media.videoHeight * ratio)
      const context = canvas.getContext('2d')
      if (!context) throw new Error('无法创建画面画布')
      context.drawImage(media, 0, 0, canvas.width, canvas.height)
      return { time: media.currentTime, image: canvas.toDataURL('image/jpeg', .85) }
    })
  }

  return { items: library.items, busy: library.busy, error: library.error,
    canCapture, saved: library.saved, save, remove: library.remove }
}
