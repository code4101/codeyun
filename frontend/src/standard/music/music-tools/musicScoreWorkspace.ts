import { listMusicJobScores, type MusicScoreInfo } from '@/api/musicTools'
import { isPianoStemScoreKind, normalizeScoreNotes, scoreKinds, type ScoreKind, type ScoreNote } from './musicScoreModel'

interface ScoreState {
  kind: ScoreKind
  available: MusicScoreInfo[]
  info: MusicScoreInfo | null
  notes: ScoreNote[]
  loading: boolean
  playing: boolean
  time: number
  duration: number
}

interface ScoreWorkspaceOptions {
  beforePlay: () => void
  selectPianoTrack: () => void
  persist: () => void
  error: (message: string) => void
}

const emptyScore = (kind: ScoreKind): ScoreState => ({
  kind, available: [], info: null, notes: [], loading: false, playing: false, time: 0, duration: 0,
})

const scorePreferenceOrder: readonly ScoreKind[] = [
  'melody_skeleton', 'piano_stem_transcription_clean', 'piano_stem_transcription', 'piano_solo_score',
]

export function createMusicScoreWorkspace(options: ScoreWorkspaceOptions) {
  const listeners = new Set<() => void>()
  let state = emptyScore('piano_solo_score')
  let catalogRequest: AbortController | null = null
  let notesRequest: AbortController | null = null
  let audio: AudioContext | null = null
  let animation: number | null = null
  let generation = 0
  let startedAt = 0
  let baseTime = 0
  const scheduled = new Set<string>()
  const voices = new Map<OscillatorNode, GainNode>()

  function update(changes: Partial<ScoreState>) {
    state = { ...state, ...changes }
    listeners.forEach(listener => listener())
  }

  function stopVoices() {
    for (const [oscillator, gain] of voices) {
      oscillator.onended = null
      oscillator.stop()
      oscillator.disconnect()
      gain.disconnect()
    }
    voices.clear()
    scheduled.clear()
  }

  function stop() {
    generation += 1
    if (animation !== null) window.cancelAnimationFrame(animation)
    animation = null
    stopVoices()
    if (state.playing) update({ playing: false })
  }

  function reset(kind = state.kind) {
    catalogRequest?.abort()
    notesRequest?.abort()
    catalogRequest = null
    notesRequest = null
    stop()
    update(emptyScore(kind))
  }

  async function loadNotes(kind: ScoreKind, reportError: boolean) {
    notesRequest?.abort()
    const request = new AbortController()
    notesRequest = request
    stop()
    const info = state.available.find(score => score.kind === kind) ?? null
    const url = info?.files.find(file => file.key === 'notes')?.url
    update({ kind, info, notes: [], time: 0, duration: 0, loading: Boolean(url) })
    try {
      if (!url || !info) return
      const response = await fetch(url, { signal: request.signal })
      if (!response.ok) throw new Error(`Score notes request failed: ${response.status}`)
      const payload = await response.json()
      if (request.signal.aborted) return
      const notes = normalizeScoreNotes(payload, info.tempo_bpm)
      update({ notes, duration: notes.reduce((duration, note) => Math.max(duration, note.end), 0) })
    } catch (error) {
      if (request.signal.aborted) return
      console.error(error)
      if (reportError) options.error('加载谱面失败')
    } finally {
      if (notesRequest === request) {
        notesRequest = null
        update({ loading: false })
        if (reportError) options.persist()
      }
    }
  }

  async function selectJob(jobId: string, preferredKind: ScoreKind) {
    reset(preferredKind)
    const request = new AbortController()
    catalogRequest = request
    update({ loading: true })
    try {
      const { scores } = await listMusicJobScores(jobId, request.signal)
      if (request.signal.aborted) return
      const kinds = new Set(scores.map(score => score.kind))
      const preferred = state.kind
      const kind = kinds.has(preferred)
        ? preferred
        : scorePreferenceOrder.find(candidate => kinds.has(candidate)) ?? 'piano_solo_score'
      update({ available: scores })
      catalogRequest = null
      await loadNotes(kind, false)
    } catch (error) {
      if (request.signal.aborted) return
      if ((error as { response?: { status?: number } })?.response?.status !== 404) console.error(error)
      update({ loading: false })
    } finally {
      if (catalogRequest === request) catalogRequest = null
    }
  }

  function changeKind(kind: ScoreKind) {
    if (kind === state.kind) return
    if (isPianoStemScoreKind(kind)) options.selectPianoTrack()
    if (catalogRequest) {
      update({ kind })
      return
    }
    void loadNotes(kind, true)
  }

  function playNote(context: AudioContext, note: ScoreNote, when: number) {
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    const duration = Math.max(0.08, note.end - note.start)
    const velocity = Math.min(1, Math.max(0.12, note.velocity / 127))
    oscillator.type = 'triangle'
    oscillator.frequency.setValueAtTime(440 * 2 ** ((note.note - 69) / 12), when)
    gain.gain.setValueAtTime(0.0001, when)
    gain.gain.exponentialRampToValueAtTime(0.18 * velocity, when + 0.018)
    gain.gain.exponentialRampToValueAtTime(0.06 * velocity, when + Math.min(duration * 0.55, 0.8))
    gain.gain.exponentialRampToValueAtTime(0.0001, when + duration + 0.18)
    oscillator.connect(gain)
    gain.connect(context.destination)
    oscillator.onended = () => {
      oscillator.disconnect()
      gain.disconnect()
      voices.delete(oscillator)
    }
    oscillator.start(when)
    oscillator.stop(when + duration + 0.22)
    voices.set(oscillator, gain)
  }

  function tick() {
    if (!state.playing || !audio) return
    const time = baseTime + (performance.now() - startedAt) / 1000
    if (time >= state.duration) {
      stop()
      update({ time: 0 })
      return
    }
    for (const note of state.notes) {
      if (note.start < time - 0.02) continue
      if (note.start > time + 0.35) break
      if (scheduled.has(note.id)) continue
      scheduled.add(note.id)
      playNote(audio, note, audio.currentTime + Math.max(0, note.start - time))
    }
    update({ time })
    animation = window.requestAnimationFrame(tick)
  }

  async function togglePlayback() {
    if (state.playing) {
      stop()
      return
    }
    if (!state.notes.length) return
    const run = ++generation
    options.beforePlay()
    try {
      const BrowserAudioContext = window.AudioContext ?? (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
      if (!BrowserAudioContext) throw new Error('Web Audio unavailable')
      audio ??= new BrowserAudioContext()
      if (audio.state === 'suspended') await audio.resume()
      if (run !== generation) return
      baseTime = Math.min(state.time, Math.max(0, state.duration - 0.05))
      startedAt = performance.now()
      update({ playing: true })
      tick()
    } catch (error) {
      if (run !== generation) return
      stop()
      console.error(error)
      options.error('谱面演奏失败，浏览器可能拦截了音频播放')
    }
  }

  function seek(seconds: number) {
    const time = Math.min(state.duration, Math.max(0, seconds))
    stopVoices()
    if (state.playing) {
      baseTime = time
      startedAt = performance.now()
    }
    update({ time })
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    selectJob, changeKind, togglePlayback, seek, stop, reset,
    dispose() {
      reset()
      if (audio) void audio.close()
      audio = null
    },
  }
}

export const isScoreKind = (kind: unknown): kind is ScoreKind =>
  typeof kind === 'string' && Object.prototype.hasOwnProperty.call(scoreKinds, kind)
