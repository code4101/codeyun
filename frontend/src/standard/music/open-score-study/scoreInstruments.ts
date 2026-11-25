import type { OpenScorePart } from '@/api/musicTools'
import { partGroup } from './scoreModel'

export const SOUNDFONT_BASE_URL = 'https://gleitz.github.io/midi-js-soundfonts/FluidR3_GM'

interface VoiceProfile {
  wave: OscillatorType
  gain: number
  attack: number
  release: number
}

interface SampleProfile {
  instrument: string
  gain: number
  attack: number
  release: number
}

type AudioContextConstructor = new () => AudioContext

export const getAudioContextConstructor = (): AudioContextConstructor | null => {
  if (typeof window === 'undefined') return null
  const browserWindow = window as Window & { webkitAudioContext?: AudioContextConstructor }
  return window.AudioContext || browserWindow.webkitAudioContext || null
}

export const noteToFrequency = (pitch: number) => 440 * 2 ** ((pitch - 69) / 12)

export const midiToFlatNoteName = (pitch: number) => {
  const names = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B']
  const octave = Math.floor(pitch / 12) - 1
  return `${names[((pitch % 12) + 12) % 12]}${octave}`
}

export const sampleProfile = (part: OpenScorePart): SampleProfile | null => {
  const text = `${part.name} ${part.role}`.toLowerCase()
  if (text.includes('violin')) return { instrument: 'violin', gain: 0.85, attack: 0.008, release: 0.12 }
  if (text.includes('viola')) return { instrument: 'viola', gain: 0.8, attack: 0.01, release: 0.14 }
  if (text.includes('cello')) return { instrument: 'cello', gain: 0.82, attack: 0.012, release: 0.16 }
  if (text.includes('bassoon')) return { instrument: 'bassoon', gain: 0.78, attack: 0.014, release: 0.14 }
  if (text.includes('bass') || text.includes('contrabass')) return { instrument: 'contrabass', gain: 0.78, attack: 0.012, release: 0.16 }
  if (text.includes('strings') || text.includes('弦乐')) return { instrument: 'string_ensemble_1', gain: 0.72, attack: 0.018, release: 0.18 }
  if (text.includes('piano') || text.includes('钢琴')) return { instrument: 'acoustic_grand_piano', gain: 0.82, attack: 0.004, release: 0.2 }
  if (text.includes('flute')) return { instrument: 'flute', gain: 0.8, attack: 0.012, release: 0.12 }
  if (text.includes('oboe')) return { instrument: 'oboe', gain: 0.74, attack: 0.012, release: 0.12 }
  if (text.includes('clarinet')) return { instrument: 'clarinet', gain: 0.78, attack: 0.014, release: 0.14 }
  if (text.includes('horn')) return { instrument: 'french_horn', gain: 0.78, attack: 0.02, release: 0.18 }
  if (text.includes('trumpet')) return { instrument: 'trumpet', gain: 0.7, attack: 0.01, release: 0.14 }
  if (text.includes('trombone')) return { instrument: 'trombone', gain: 0.72, attack: 0.012, release: 0.16 }
  if (text.includes('soprano') || text.includes('alto') || text.includes('tenor') || text.includes('choir')) return { instrument: 'choir_aahs', gain: 0.76, attack: 0.02, release: 0.2 }
  return null
}

export const voiceProfile = (part: OpenScorePart): VoiceProfile => {
  const group = partGroup(part)
  const text = `${part.name} ${part.role}`.toLowerCase()
  if (group === '键盘') return { wave: 'triangle', gain: 0.2, attack: 0.008, release: 0.16 }
  if (group === '弦乐' || group === '独奏') {
    return { wave: text.includes('cello') || text.includes('bass') ? 'sawtooth' : 'triangle', gain: 0.17, attack: 0.03, release: 0.2 }
  }
  if (group === '木管') return { wave: 'sine', gain: 0.18, attack: 0.018, release: 0.16 }
  if (group === '铜管') return { wave: 'square', gain: 0.12, attack: 0.012, release: 0.18 }
  if (group === '低音/节奏') return { wave: 'sawtooth', gain: 0.15, attack: 0.008, release: 0.14 }
  if (group === '人声') return { wave: 'sine', gain: 0.16, attack: 0.03, release: 0.2 }
  return { wave: 'sine', gain: 0.16, attack: 0.02, release: 0.16 }
}

