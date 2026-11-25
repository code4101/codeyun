const timeoutMs = 12_000

/** Check both decodability and the selected offset before opening the real player. */
export function probeVideo(url: string, start: number, signal: AbortSignal): Promise<boolean> {
  if (!url || signal.aborted) return Promise.resolve(false)
  return new Promise(resolve => {
    const video = document.createElement('video')
    let target = 0
    let seeking = false
    let finished = false
    const abort = () => finish(false)
    const timeout = window.setTimeout(abort, timeoutMs)
    function finish(playable: boolean) {
      if (finished) return
      finished = true
      window.clearTimeout(timeout)
      signal.removeEventListener('abort', abort)
      video.onloadedmetadata = video.oncanplay = video.onseeked = video.onerror = null
      video.removeAttribute('src')
      video.load()
      resolve(playable)
    }
    signal.addEventListener('abort', abort, { once: true })
    video.preload = 'auto'
    video.muted = true
    video.playsInline = true
    video.oncanplay = () => { if (!seeking) finish(true) }
    video.onseeked = () => finish(!seeking || Math.abs(video.currentTime - target) <= 1.5)
    video.onerror = abort
    video.onloadedmetadata = () => {
      const duration = video.duration
      if (!Number.isFinite(duration) || duration <= 0) { finish(false); return }
      target = Math.min(Math.max(0, start), Math.max(0, duration - 0.2))
      if (target <= 0.1) return
      try {
        seeking = true
        video.currentTime = target
      } catch {
        finish(false)
      }
    }
    video.src = url.split('#', 1)[0] ?? ''
    video.load()
  })
}
