import { onScopeDispose, shallowRef } from 'vue'
import { getNoteTypePaletteState, subscribeNoteTypePalette } from './noteTypePaletteState'

/** Reactive palette snapshot for the remaining Vue views. */
export function useVueNoteTypePalette() {
  const palette = shallowRef(getNoteTypePaletteState())
  const unsubscribe = subscribeNoteTypePalette(() => { palette.value = getNoteTypePaletteState() })
  onScopeDispose(unsubscribe)
  return palette
}
