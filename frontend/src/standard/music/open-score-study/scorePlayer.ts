import type { OpenScoreNote, OpenScoreWork } from '@/api/musicTools'
import { defaultPartVolume } from './scoreModel'
import { getAudioContextConstructor, midiToFlatNoteName, noteToFrequency, sampleProfile, SOUNDFONT_BASE_URL, voiceProfile } from './scoreInstruments'

export type TrackMix = { enabled: boolean; volume: number }
type Snapshot = { time: number; status: 'paused' | 'preparing' | 'playing'; error: string }
type SampleProfile = NonNullable<ReturnType<typeof sampleProfile>>
type Track = ReturnType<typeof makeTrack>

const headroom = .45
const preloadWindow = 2.5
const preloadTimeout = 1200

function makeTrack(part: OpenScoreWork['parts'][number]) {
  const notes = [...part.notes].sort((left, right) => left.start - right.start)
  let lastEnd = 0
  const ends = notes.map(note => lastEnd = Math.max(lastEnd, note.start + note.duration))
  return { notes, ends, cursor: 0, sample: sampleProfile(part), voice: voiceProfile(part), bus: null as GainNode | null,
    mix: { enabled: true, volume: defaultPartVolume(part) }, active: new Map<AudioScheduledSourceNode, GainNode>() }
}

function positionTrack(track: Track, time: number) {
  // Prefix maximum end times let seeks retain sustained notes without scanning past bars.
  let left = 0, right = track.ends.length
  while (left < right) {
    const middle = Math.floor((left + right) / 2)
    if (track.ends[middle]! <= time) left = middle + 1
    else right = middle
  }
  track.cursor = left
}

function stopTrack(track: Track) {
  for (const [node, envelope] of track.active) {
    node.onended = null
    try { node.stop() } catch { /* The source already ended. */ }
    node.disconnect()
    envelope.disconnect()
  }
  track.active.clear()
}

function sampleKey(instrument: SampleProfile, pitch: number) {
  return `${instrument.instrument}:${midiToFlatNoteName(pitch)}`
}

export function createScorePlayer(work: OpenScoreWork) {
  const duration = Math.max(0, work.duration)
  const tracks = work.parts.map(makeTrack)
  const listeners = new Set<() => void>()
  const samples = new Map<string, AudioBuffer | null>()
  const inFlight = new Map<string, Promise<AudioBuffer | null>>()
  const sampleRequests = new AbortController()
  let current: Snapshot = { time: 0, status: 'paused', error: '' }
  let context: AudioContext | null = null
  let generation = 0
  let disposed = false
  let frame: number | undefined
  let origin = 0
  let offset = 0

  function publish(changes: Partial<Snapshot>) {
    current = { ...current, ...changes }
    for (const listener of listeners) listener()
  }

  function position() {
    return current.status === 'playing' && context ? Math.min(duration, offset + context.currentTime - origin) : current.time
  }

  function loadSample(audio: AudioContext, instrument: SampleProfile, pitch: number) {
    const key = sampleKey(instrument, pitch)
    if (samples.has(key)) return Promise.resolve(samples.get(key) ?? null)
    const existing = inFlight.get(key)
    if (existing) return existing
    const url = `${SOUNDFONT_BASE_URL}/${instrument.instrument}-mp3/${midiToFlatNoteName(pitch)}.mp3`
    const request = fetch(url, { signal: sampleRequests.signal })
      .then(response => response.ok ? response.arrayBuffer() : null)
      .then(bytes => bytes && !disposed ? audio.decodeAudioData(bytes) : null)
      .catch(() => null)
      .then(buffer => { if (!disposed) samples.set(key, buffer); return buffer })
      .finally(() => inFlight.delete(key))
    inFlight.set(key, request)
    return request
  }

  async function preload(audio: AudioContext, start: number) {
    const tasks = new Set<Promise<AudioBuffer | null>>()
    for (const track of tracks) {
      if (!track.mix.enabled || !track.sample) continue
      positionTrack(track, start)
      for (let i = track.cursor; i < track.notes.length; i += 1) {
        const note = track.notes[i]!
        if (note.start > start + preloadWindow) break
        if (note.start + note.duration > start) tasks.add(loadSample(audio, track.sample, note.pitch))
      }
    }
    let timer: ReturnType<typeof setTimeout> | undefined
    try { await Promise.race([Promise.all(tasks), new Promise<void>(resolve => { timer = setTimeout(resolve, preloadTimeout) })]) }
    finally { clearTimeout(timer) }
  }

  function startNote(audio: AudioContext, track: Track, note: OpenScoreNote, at: number, length: number) {
    const instrument = track.sample
    const buffer = instrument ? samples.get(sampleKey(instrument, note.pitch)) : null
    if (instrument && !buffer) void loadSample(audio, instrument, note.pitch)
    const profile = buffer && instrument ? instrument : track.voice
    const source = buffer ? audio.createBufferSource() : audio.createOscillator()
    const envelope = audio.createGain()
    const velocity = Math.max(buffer ? .18 : .12, Math.min(1, note.velocity / 127))
    const peak = Math.max(.0001, velocity * profile.gain)
    const end = at + length + profile.release
    envelope.gain.setValueAtTime(.0001, at)
    envelope.gain.exponentialRampToValueAtTime(peak, at + profile.attack)
    envelope.gain.exponentialRampToValueAtTime(Math.max(.0001, peak * (buffer ? .82 : .35)), at + Math.min(length * .45, .7))
    envelope.gain.exponentialRampToValueAtTime(.0001, end)
    if (!track.bus) return
    source.connect(envelope)
    envelope.connect(track.bus)
    track.active.set(source, envelope)
    source.onended = () => { track.active.delete(source); source.disconnect(); envelope.disconnect() }
    if ('buffer' in source) {
      source.buffer = buffer ?? null
      source.start(at, 0, length + profile.release)
    } else {
      source.type = track.voice.wave
      source.frequency.setValueAtTime(noteToFrequency(note.pitch), at)
      source.start(at)
    }
    source.stop(end + .02)
  }

  function schedule(time: number) {
    const audio = context
    if (!audio) return
    for (const track of tracks) {
      if (!track.mix.enabled) continue
      while (track.cursor < track.notes.length) {
        const note = track.notes[track.cursor]!
        if (note.start > time + headroom) break
        track.cursor += 1
        const end = note.start + note.duration
        if (end <= time) continue
        const at = audio.currentTime + Math.max(0, note.start - time)
        startNote(audio, track, note, at, Math.max(.08, end - Math.max(note.start, time)))
      }
    }
  }

  function pause(reset = false) {
    const time = reset ? 0 : position()
    generation += 1
    if (frame !== undefined) window.cancelAnimationFrame(frame)
    frame = undefined
    tracks.forEach(stopTrack)
    publish({ time, status: 'paused' })
  }

  function tick() {
    if (current.status !== 'playing') return
    const time = position()
    if (time >= duration) { pause(true); return }
    schedule(time)
    // The audio lookahead stays smooth without rerendering note lanes each animation frame.
    if (Math.abs(current.time - time) >= .08) publish({ time })
    frame = window.requestAnimationFrame(tick)
  }

  async function play() {
    const Constructor = getAudioContextConstructor()
    if (disposed || !Constructor || current.status !== 'paused' || !tracks.length || duration <= 0) return
    const ticket = ++generation
    publish({ status: 'preparing', error: '' })
    try {
      if (!context) {
        const audio = new Constructor()
        context = audio
        for (const track of tracks) {
          track.bus = audio.createGain()
          track.bus.gain.value = track.mix.volume
          track.bus.connect(audio.destination)
        }
      }
      const audio = context
      if (audio.state !== 'running') await audio.resume()
      if (ticket !== generation) return
      await preload(audio, current.time)
      if (ticket !== generation) return
      offset = current.time
      origin = audio.currentTime
      for (const track of tracks) positionTrack(track, offset)
      publish({ status: 'playing' })
      tick()
    } catch {
      if (ticket === generation) { pause(); publish({ error: '音频播放失败，请重试。' }) }
    }
  }

  function seek(seconds: number) {
    const time = seconds >= duration ? 0 : Math.max(0, seconds)
    if (current.status === 'playing' && context) {
      offset = time
      origin = context.currentTime
      for (const track of tracks) { stopTrack(track); positionTrack(track, time) }
      schedule(time)
    }
    publish({ time })
  }

  function setMix(mix: TrackMix[]) {
    const time = position()
    tracks.forEach((track, index) => {
      const next = mix[index]
      if (!next) return
      if (current.status === 'playing' && next.enabled !== track.mix.enabled) {
        stopTrack(track)
        positionTrack(track, time)
      }
      if (context && track.bus && next.volume !== track.mix.volume) track.bus.gain.setTargetAtTime(next.volume, context.currentTime, .015)
      track.mix = next
    })
  }

  return {
    getSnapshot: () => current,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    play, pause, seek, setMix,
    dispose() {
      disposed = true
      listeners.clear()
      pause()
      sampleRequests.abort()
      for (const track of tracks) track.bus?.disconnect()
      void context?.close().catch(() => {})
      context = null
      samples.clear()
    },
  }
}
