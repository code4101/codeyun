export type LibraryReaderTheme = 'standard' | 'eye-care' | 'warm' | 'dark'

export const LIBRARY_READER_THEME_OPTIONS: Array<{ value: LibraryReaderTheme; label: string }> = [
  { value: 'standard', label: '标准' },
  { value: 'eye-care', label: '护眼' },
  { value: 'warm', label: '暖黄' },
  { value: 'dark', label: '深色' },
]

export const MIN_READER_FONT_SIZE = 12
export const MAX_READER_FONT_SIZE = 24
