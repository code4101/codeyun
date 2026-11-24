import { useLayoutEffect, useRef, useState } from 'react'
import { getVolcanoPrincessMedia, type VolcanoPrincessAudioEntry } from '@/api/volcanoPrincess'

type Source = { id: number; url: string; authenticated: boolean; controller?: AbortController; objectUrl?: string;
  pending?: Promise<boolean>; failed?: boolean }

export function useAudioPlayback(entry: VolcanoPrincessAudioEntry | null, authenticated: boolean) {
  const element = useRef<HTMLAudioElement>(null)
  const source = useRef<Source | null>(null)
  const request = useRef(0)
  const [playing, setPlaying] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const id = entry?.path_id ?? null
  const url = entry?.media_url ?? ''

  function releaseSource() {
    const previous = source.current
    source.current = null
    request.current += 1
    previous?.controller?.abort()
    if (previous?.objectUrl) URL.revokeObjectURL(previous.objectUrl)
  }

  function setSource(id: number | null, url: string): Promise<boolean> | undefined {
    const audio = element.current
    if (!audio) return
    const previous = source.current
    if (previous && previous.id === id && previous.url === url && previous.authenticated === authenticated && !previous.failed) return previous.pending
    audio.pause()
    audio.removeAttribute('src')
    releaseSource()
    setPlaying(null)
    setLoading(false)
    setError('')
    if (id === null || !url) {
      audio.load()
      return
    }
    const next: Source = { id, url, authenticated }
    source.current = next
    if (!authenticated) {
      audio.src = url
      return
    }
    // Resource elements cannot attach the account's Bearer token. Anonymous playback still uses native range requests.
    const controller = new AbortController()
    next.controller = controller
    setLoading(true)
    next.pending = getVolcanoPrincessMedia(url, controller.signal).then(blob => {
      if (source.current !== next) return false
      next.objectUrl = URL.createObjectURL(blob)
      audio.src = next.objectUrl
      return true
    }).catch(() => {
      if (source.current === next) {
        next.failed = true
        setError('无法读取试听音频，请重试。')
      }
      return false
    }).finally(() => {
      next.pending = undefined
      if (source.current === next) setLoading(false)
    })
    return next.pending
  }

  useLayoutEffect(() => { void setSource(id, url) }, [id, url, authenticated])
  useLayoutEffect(() => {
    const audio = element.current
    return () => { audio?.pause(); releaseSource() }
  }, [])

  async function toggle(next: VolcanoPrincessAudioEntry) {
    const audio = element.current
    if (!audio) return
    if (source.current?.id === next.path_id && !audio.paused) {
      request.current += 1
      audio.pause()
      return
    }
    const pending = setSource(next.path_id, next.media_url)
    const attempt = ++request.current
    setError('')
    try {
      if (pending && (!await pending || request.current !== attempt)) return
      await audio.play()
    } catch (error) {
      if (request.current === attempt && !(error instanceof DOMException && error.name === 'AbortError')) setError('音频播放失败，请重试。')
    }
  }

  function updatePlaying() {
    const audio = element.current
    setPlaying(audio && !audio.paused && !audio.ended ? source.current?.id ?? null : null)
  }

  function sourceError() {
    const audio = element.current
    if (!source.current || !audio?.error || !audio.getAttribute('src')) return
    source.current.failed = true
    setError('无法读取试听音频，请重试。')
  }

  return { element, playing, loading, error, toggle, updatePlaying, sourceError }
}
