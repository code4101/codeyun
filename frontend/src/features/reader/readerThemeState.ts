import { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from './readerThemeOptions'
import './readerTheme.css'

const storageKey = 'codeyun.library.reader-theme'
const legacyKey = 'codeyun.pdf-library.preview-theme'
const listeners = new Set<() => void>()

function storedTheme(): LibraryReaderTheme {
  try {
    const value = localStorage.getItem(storageKey) || localStorage.getItem(legacyKey)
    return LIBRARY_READER_THEME_OPTIONS.find(option => option.value === value)?.value ?? 'standard'
  } catch { return 'standard' }
}

let theme = storedTheme()
export const readerThemeState = {
  getSnapshot: () => theme,
  subscribe(listener: () => void) {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  },
  set(value: LibraryReaderTheme) {
    if (value === theme) return
    theme = value
    try { localStorage.setItem(storageKey, value) } catch { /* Session-only theme. */ }
    for (const listener of [...listeners]) listener()
  },
}
