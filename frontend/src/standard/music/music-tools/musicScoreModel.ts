export interface ScoreNote {
  id: string
  start: number
  end: number
  note: number
  velocity: number
  hand: string
}

interface PianoKey {
  note: number
  name: string
  black: boolean
}

export type ScoreKind = 'piano_solo_score' | 'piano_stem_transcription' | 'piano_stem_transcription_clean' | 'melody_skeleton'

export const scoreKinds: Record<ScoreKind, string> = {
  piano_solo_score: '整曲独奏谱',
  piano_stem_transcription: '钢琴轨扒谱',
  piano_stem_transcription_clean: '钢琴轨清洗版',
  melody_skeleton: '主旋律草稿',
}

export const isPianoStemScoreKind = (kind: ScoreKind) =>
  kind === 'piano_stem_transcription' || kind === 'piano_stem_transcription_clean'

const scoreLookAheadSeconds = 5
const pianoMinNote = 28
const pianoMaxNote = 84
export const pianoKeyCount = pianoMaxNote - pianoMinNote + 1
export const pianoKeys = ((): PianoKey[] => {
  const blackPitchClasses = new Set([1, 3, 6, 8, 10])
  const names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
  return Array.from({ length: pianoKeyCount }, (_, index) => {
    const note = pianoMinNote + index
    return {
      note,
      name: `${names[note % 12]}${Math.floor(note / 12) - 1}`,
      black: blackPitchClasses.has(note % 12),
    }
  })
})()

export const activePitches = (notes: readonly ScoreNote[], now: number) =>
  new Set(notes.filter(note => note.start <= now && note.end >= now).map(note => note.note))

export const visibleRollNotes = (notes: readonly ScoreNote[], now: number) => {
  const laneHeight = 206
  const maxNoteHeight = 70
  return notes
    .filter((note) => note.note >= pianoMinNote && note.note <= pianoMaxNote)
    .filter((note) => note.end >= now - 0.2 && note.start <= now + scoreLookAheadSeconds)
    .map((note) => {
      const lane = note.note - pianoMinNote
      const left = (lane / pianoKeyCount) * 100
      const width = Math.max(0.8, 100 / pianoKeyCount)
      const startOffset = note.start - now
      const rawBottom = ((scoreLookAheadSeconds - startOffset) / scoreLookAheadSeconds) * laneHeight
      const rawHeight = Math.min(maxNoteHeight, ((note.end - note.start) / scoreLookAheadSeconds) * laneHeight)
      const rawTop = rawBottom - rawHeight
      const top = Math.max(0, rawTop)
      const bottom = Math.min(laneHeight, rawBottom)
      const height = Math.max(0, bottom - top)
      return {
        ...note,
        left,
        width,
        top,
        height,
        active: note.start <= now && note.end >= now,
      }
    })
    .filter((note) => note.height > 0)
}

const MAJOR_SCALE_PITCH_CLASSES = [0, 2, 4, 5, 7, 9, 11]
const DEGREE_LABELS = ['1', '2', '3', '4', '5', '6', '7']

const inferMajorTonic = (notes: ScoreNote[]) => {
  if (!notes.length) return 0
  const pitchClasses = notes.map((note) => ((Math.round(note.note) % 12) + 12) % 12)
  const lastPitchClass = pitchClasses[pitchClasses.length - 1]
  let bestTonic = 0
  let bestScore = Number.NEGATIVE_INFINITY
  for (let tonic = 0; tonic < 12; tonic += 1) {
    const scale = new Set(MAJOR_SCALE_PITCH_CLASSES.map((step) => (tonic + step) % 12))
    const score =
      pitchClasses.reduce((sum, pitchClass) => sum + (scale.has(pitchClass) ? 1 : -0.4), 0) +
      (lastPitchClass === tonic ? 3 : 0) +
      (lastPitchClass === (tonic + 7) % 12 ? 1 : 0)
    if (score > bestScore) {
      bestScore = score
      bestTonic = tonic
    }
  }
  return bestTonic
}

const noteToJianpu = (note: number, tonic: number) => {
  const pitchClass = ((Math.round(note) % 12) + 12) % 12
  const relative = (pitchClass - tonic + 12) % 12
  const scaleIndex = MAJOR_SCALE_PITCH_CLASSES.indexOf(relative)
  const octaveOffset = Math.floor((Math.round(note) - (60 + tonic)) / 12)
  const octaveMark = octaveOffset > 0 ? "'".repeat(Math.min(3, octaveOffset)) : octaveOffset < 0 ? ','.repeat(Math.min(3, -octaveOffset)) : ''
  if (scaleIndex >= 0) {
    return `${DEGREE_LABELS[scaleIndex]}${octaveMark}`
  }
  const loweredIndex = MAJOR_SCALE_PITCH_CLASSES.indexOf((relative + 1) % 12)
  if (loweredIndex >= 0) {
    return `b${DEGREE_LABELS[loweredIndex]}${octaveMark}`
  }
  const raisedIndex = MAJOR_SCALE_PITCH_CLASSES.indexOf((relative + 11) % 12)
  if (raisedIndex >= 0) {
    return `#${DEGREE_LABELS[raisedIndex]}${octaveMark}`
  }
  return `?${octaveMark}`
}

export const buildJianpuDraft = (notes: readonly ScoreNote[], kind: string | undefined) => {
  if (!notes.length || (kind !== 'melody_skeleton' && kind !== 'piano_stem_transcription_clean')) {
    return ''
  }
  const melody = notes
    .filter((note) => note.end > note.start && note.note >= 36 && note.note <= 96)
    .sort((a, b) => a.start - b.start)
    .slice(0, 80)
  if (!melody.length) return ''
  const tonic = inferMajorTonic(melody)
  const tokens = melody.map((note) => noteToJianpu(note.note, tonic))
  const grouped: string[] = []
  for (let index = 0; index < tokens.length; index += 1) {
    grouped.push(tokens[index])
    if ((index + 1) % 8 === 0 && index !== tokens.length - 1) {
      grouped.push('|')
    }
  }
  return grouped.join(' ')
}

export function normalizeScoreNotes(payload: { tempo_bpm?: unknown; notes?: unknown } | null, fallbackTempo: number | null) {
  const tempo = Number(payload?.tempo_bpm || fallbackTempo || 80)
  const rawNotes: unknown[] = Array.isArray(payload?.notes) ? payload.notes : []
  return rawNotes
    .map((raw, index): ScoreNote | null => {
      if (raw === null || typeof raw !== 'object') return null
      const item = raw as Record<string, unknown>
      const note = Number(item.note)
      const beat = Number(item.beat)
      const durationBeat = Number(item.dur)
      const rawStart = Number(item.start)
      const rawEnd = Number(item.end)
      const hasSecondTiming = Number.isFinite(rawStart) && Number.isFinite(rawEnd) && rawEnd > rawStart
      const hasBeatTiming = Number.isFinite(tempo) && tempo > 0
        && Number.isFinite(beat) && Number.isFinite(durationBeat) && durationBeat > 0
      if (!Number.isFinite(note) || note < 0 || note > 127 || (!hasSecondTiming && !hasBeatTiming)) return null
      const start = hasSecondTiming ? rawStart : (beat * 60) / tempo
      const end = hasSecondTiming ? rawEnd : ((beat + Math.max(0.05, durationBeat)) * 60) / tempo
      const velocity = Number(item.velocity || 72)
      return {
        id: `${index}:${note}:${start}`,
        start,
        end,
        note,
        velocity: Number.isFinite(velocity) ? velocity : 72,
        hand: String(item.hand || ''),
      }
    })
    .filter((note): note is ScoreNote => note !== null)
    .sort((a, b) => a.start - b.start)
}
