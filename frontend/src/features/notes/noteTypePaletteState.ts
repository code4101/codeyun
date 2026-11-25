interface PaletteState {
  items: Readonly<Record<string, unknown>>
  loaded: boolean
  generation: number
}

let snapshot: PaletteState = { items: {}, loaded: false, generation: 0 }
const listeners = new Set<() => void>()

export const getNoteTypePaletteState = () => snapshot
export function subscribeNoteTypePalette(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

function publish(next: PaletteState) {
  snapshot = next
  for (const listener of [...listeners]) listener()
}

export function setNoteTypePaletteItems(items: PaletteState['items']) {
  publish({ ...snapshot, items, loaded: true })
}

let noteTypePaletteLoadPromiseState: Promise<unknown[]> | null = null

export const getNoteTypePaletteLoadPromiseState = () => noteTypePaletteLoadPromiseState

export const setNoteTypePaletteLoadPromiseState = (value: Promise<unknown[]> | null) => {
  noteTypePaletteLoadPromiseState = value
}

export const resetNoteTypePaletteState = () => {
  noteTypePaletteLoadPromiseState = null
  publish({ items: {}, loaded: false, generation: snapshot.generation + 1 })
}
