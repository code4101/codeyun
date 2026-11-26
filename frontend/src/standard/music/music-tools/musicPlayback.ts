import type { MusicStem } from '@/api/musicTools'

interface PlaybackTrack {
  key: MusicStem
  enabled: boolean
  volume: number
}

interface PlaybackOptions {
  tracks: readonly PlaybackTrack[]
  clockPriority: readonly MusicStem[]
  time: { value: number }
  duration: { value: number }
  playing: { value: boolean }
  beforePlay: () => void
  persist: () => void
  onError: (error: unknown) => void
}

export function formatPlaybackTime(seconds: number) {
  const safeSeconds = Number.isFinite(seconds) ? Math.max(0, seconds) : 0
  return `${Math.floor(safeSeconds / 60)}:${String(Math.floor(safeSeconds % 60)).padStart(2, '0')}`
}

export function createMusicPlayback(options: PlaybackOptions) {
  const { clockPriority, time, duration, playing, persist } = options
  const audios = new Map<MusicStem, HTMLAudioElement>()
  let playGeneration = 0

  function enabledAudios() {
    return options.tracks
      .filter(track => track.enabled)
      .map(track => audios.get(track.key))
      .filter((audio): audio is HTMLAudioElement => Boolean(audio))
  }

  function clockStem() {
    return clockPriority.find(stem => audios.has(stem) && options.tracks.find(track => track.key === stem)?.enabled)
      ?? 'original'
  }

  function setAudioTime(audio: HTMLAudioElement, seconds: number) {
    try {
      audio.currentTime = Math.max(0, seconds)
    } catch (error) {
      console.warn('Failed to sync audio time', error)
    }
  }

  function applyVolume(stem: MusicStem) {
    const audio = audios.get(stem)
    const track = options.tracks.find(item => item.key === stem)
    if (!audio || !track) return
    audio.volume = track.volume
    audio.muted = !track.enabled || track.volume <= 0
  }

  function applyAllVolumes() {
    for (const { key } of options.tracks) applyVolume(key)
  }

  function attach(stem: MusicStem, audio: HTMLAudioElement) {
    audios.set(stem, audio)
    applyVolume(stem)
    if (time.value > 0) setAudioTime(audio, time.value)
    return () => {
      audio.pause()
      if (audios.get(stem) !== audio) return
      audios.delete(stem)
      if (!audios.size) pause()
    }
  }

  function pause() {
    playGeneration += 1
    for (const audio of audios.values()) audio.pause()
    playing.value = false
  }

  async function play(audiosToPlay: HTMLAudioElement[]) {
    const generation = ++playGeneration
    try {
      await Promise.all(audiosToPlay.map(audio => audio.play()))
      if (generation === playGeneration) playing.value = true
    } catch (error) {
      if (generation !== playGeneration) return
      pause()
      options.onError(error)
    }
  }

  async function toggle() {
    if (playing.value) {
      pause()
      return
    }
    const enabled = enabledAudios()
    if (!enabled.length) return
    options.beforePlay()
    for (const audio of enabled) setAudioTime(audio, time.value)
    await play(enabled)
  }

  function seek(seconds: number) {
    time.value = seconds
    for (const audio of audios.values()) setAudioTime(audio, seconds)
    persist()
  }

  function syncTrackSettings() {
    applyAllVolumes()
    for (const audio of audios.values()) {
      if (time.value > 0) setAudioTime(audio, time.value)
    }
  }

  async function syncEnabledTracks() {
    applyAllVolumes()
    for (const track of options.tracks) {
      const audio = audios.get(track.key)
      if (!audio) continue
      setAudioTime(audio, time.value)
      if (!track.enabled) audio.pause()
    }
    if (playing.value) {
      const enabled = enabledAudios()
      if (enabled.length) await play(enabled)
      else pause()
    }
  }

  function loadedMetadata(stem: MusicStem, audio: HTMLAudioElement) {
    if (audios.get(stem) !== audio) return
    if (time.value > 0) setAudioTime(audio, Math.min(time.value, audio.duration || time.value))
    if (stem === 'original' && audio.duration && Number.isFinite(audio.duration)) {
      duration.value = audio.duration
      if (time.value > audio.duration) seek(audio.duration)
    }
  }

  function timeUpdate(stem: MusicStem, audio: HTMLAudioElement) {
    if (audios.get(stem) !== audio || stem !== clockStem() || Math.abs(audio.currentTime - time.value) < 0.2) return
    time.value = audio.currentTime
    persist()
  }

  function ended(stem: MusicStem, audio: HTMLAudioElement) {
    if (audios.get(stem) !== audio || stem !== clockStem()) return
    pause()
    time.value = 0
    persist()
  }

  function reset(resetTime: boolean) {
    pause()
    audios.clear()
    duration.value = 0
    if (resetTime) time.value = 0
  }

  return { attach, pause, toggle, seek, syncTrackSettings, syncEnabledTracks, applyVolume, applyAllVolumes, loadedMetadata, timeUpdate, ended, reset }
}
