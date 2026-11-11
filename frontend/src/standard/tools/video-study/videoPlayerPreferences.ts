export interface VideoPlayerSettings {
  quality: number
  source: 'online' | 'local'
  playbackRate: number
  muted: boolean
  loop: boolean
}

function normalize(value: Partial<VideoPlayerSettings>): VideoPlayerSettings {
  return {
    quality: Number.isInteger(value.quality) && value.quality! > 0 && value.quality! <= 1000 ? value.quality! : 64,
    source: value.source === 'local' ? 'local' : 'online',
    playbackRate: Number.isFinite(value.playbackRate) && value.playbackRate! >= .25 && value.playbackRate! <= 4 ? value.playbackRate! : 1,
    muted: value.muted === true,
    loop: value.loop === true,
  }
}

/** Browser-local, account-scoped preferences. SDK storage is confined to the same
 * namespace inside the player iframe, so DPlayer's global keys cannot mix users.
 * Read/merge on each write preserves unrelated changes from other open videos.
 */
export function createVideoPlayerPreferences(owner: string, storage: Storage = localStorage) {
  const prefix = `codeyun.video-study.player:${encodeURIComponent(owner)}:`
  const key = prefix + 'settings'
  const sdkPrefix = prefix + 'sdk:'
  const get = (name: string) => { try { return storage.getItem(name) } catch { return null } }
  const set = (name: string, value: string) => { try { storage.setItem(name, value) } catch { /* Storage may be unavailable; playback still works. */ } }
  const remove = (name: string) => { try { storage.removeItem(name) } catch { /* Unavailable storage. */ } }
  function read(): VideoPlayerSettings {
    try { const value = JSON.parse(get(key) || '{}'); return normalize(value && typeof value === 'object' ? value : {}) }
    catch { return normalize({}) }
  }
  function update(patch: Partial<VideoPlayerSettings>) { set(key, JSON.stringify(normalize({ ...read(), ...patch }))) }
  function sdkKeys() {
    const keys: string[] = []
    try { for (let i = 0; i < storage.length; i++) { const k = storage.key(i); if (k?.startsWith(sdkPrefix)) keys.push(k.slice(sdkPrefix.length)) } } catch { /* Unavailable storage. */ }
    return keys
  }
  const sdkStorage: Storage = {
    get length() { return sdkKeys().length },
    key(index) { return sdkKeys()[index] ?? null },
    getItem(name) {
      const value = get(sdkPrefix + name)
      if (value !== null && ['dplayer-volume', 'dplayer-danmaku-opacity'].includes(name) && (!Number.isFinite(Number(value)) || Number(value) < 0 || Number(value) > 1)) return null
      if (value !== null && ['dplayer-danmaku-show', 'dplayer-danmaku-unlimited', 'dplayer-subtitle-show'].includes(name) && !['0', '1'].includes(value)) return null
      return value
    },
    setItem(name, value) { set(sdkPrefix + name, String(value)) },
    removeItem(name) { remove(sdkPrefix + name) },
    clear() { sdkKeys().forEach(name => remove(sdkPrefix + name)) },
  }
  return { read, update, sdkStorage }
}
