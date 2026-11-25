import React, { useState } from 'react'
import { SettingsBranch } from '../../components/settings/SettingsBranch'
import { filterSettings, type SettingNode } from '@/components/settings/settingsTree'
import { LIBRARY_READER_THEME_OPTIONS, MAX_READER_FONT_SIZE, MIN_READER_FONT_SIZE, type LibraryReaderTheme } from './readerThemeOptions'
import './readerSettings.css'

export interface ReaderSettingsProps {
  theme: LibraryReaderTheme
  onTheme: (value: LibraryReaderTheme) => void
  fontSize?: number
  onFontSize?: (value: number) => void
  sections?: readonly SettingNode[]
  appearanceLabel?: string
  themeDescription?: string
}

export function ReaderSettingsPanel({ theme, onTheme, fontSize, onFontSize, sections, appearanceLabel, themeDescription }: ReaderSettingsProps) {
  const [query, setQuery] = useState('')
  const appearance: SettingNode = {
    id: 'appearance', kind: 'group', label: appearanceLabel ?? '阅读外观', description: themeDescription ?? '主题应用于所有阅读器。',
    children: [{
      id: 'theme', kind: 'select', label: '主题', options: LIBRARY_READER_THEME_OPTIONS,
      read: () => theme, write: value => {
        const option = LIBRARY_READER_THEME_OPTIONS.find(item => item.value === value)
        if (option) onTheme(option.value)
      },
    }],
  }
  if (fontSize !== undefined && onFontSize) appearance.children.push({
    id: 'fontSize', kind: 'number', label: '字号（px）', min: MIN_READER_FONT_SIZE, max: MAX_READER_FONT_SIZE, read: () => fontSize, write: onFontSize,
  })
  const filtered = filterSettings([appearance, ...(sections ?? [])], query)
  return <section className="reader-settings">
    <input type="search" aria-label="搜索配置" placeholder="搜索配置" value={query} onChange={event => setQuery(event.currentTarget.value)} />
    <SettingsBranch key={query.trim()} nodes={filtered} />
    {!filtered.length && <p>没有匹配的配置</p>}
  </section>
}
