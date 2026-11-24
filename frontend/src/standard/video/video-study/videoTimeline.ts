const hour = 3600
const positionPrefix = 'codeyun.video-study.position:'

export function videoDurationScale(duration: number, position?: number) {
  if (!Number.isFinite(duration) || duration <= 0) return
  const hours = Math.ceil(duration / hour)
  const limit = hours * hour
  const bookmark = position !== undefined && Number.isFinite(position) && position > 0
    ? Math.min(position, duration) : undefined
  return {
    hours,
    fill: 100 * duration / limit,
    bookmark,
    bookmarkOffset: bookmark === undefined ? undefined : 100 * bookmark / limit,
  }
}

export function createVideoPlaybackPositions(owner: string, storage: Storage = localStorage) {
  const prefix = `${positionPrefix}${encodeURIComponent(owner)}:`
  function readAll(): Record<string, number> {
    const result: Record<string, number> = Object.create(null)
    try {
      for (let i = 0; i < storage.length; i++) {
        const key = storage.key(i)
        if (!key?.startsWith(prefix)) continue
        const seconds = Number(storage.getItem(key))
        if (Number.isFinite(seconds) && seconds > 0) result[key.slice(prefix.length)] = seconds
      }
    } catch { /* Storage may be unavailable. */ }
    return result
  }
  function save(id: string, seconds: number) {
    if (!Number.isFinite(seconds) || seconds <= 0) return
    try { storage.setItem(prefix + id, String(seconds)) } catch { /* Playback remains available. */ }
  }
  return { readAll, save, prefix }
}
