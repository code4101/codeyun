import { computed, shallowRef } from 'vue'
import { readerThemeState } from './readerThemeState'

export { LIBRARY_READER_THEME_OPTIONS, type LibraryReaderTheme } from './readerThemeOptions'

const theme = shallowRef(readerThemeState.getSnapshot())
readerThemeState.subscribe(() => { theme.value = readerThemeState.getSnapshot() })
export const libraryReaderTheme = computed({ get: () => theme.value, set: readerThemeState.set })
export const libraryReaderThemeClass = computed(() => `is-reader-theme-${theme.value}`)
