import React from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { LIBRARY_READER_THEME_OPTIONS } from '@/features/reader/readerThemeOptions'
import { withUiLevel } from '@/router/uiPresentation'
import { readerLocation } from './bookReaderRoute'
import { readerTabKey } from './readerWorkspaceState'
import type { ReaderContent, ReaderSnapshot } from './readerWorkspaceView'

export function ReaderWorkspaceMenu({ content, snapshot, hidden, enterImmersion }: {
  content: ReaderContent; snapshot: ReaderSnapshot; hidden: boolean; enterImmersion: () => Promise<void>
}) {
  const current = snapshot.tabs.find(tab => readerTabKey(tab) === snapshot.active)
  const pageHref = content.resolve(snapshot.shelfActive
    ? { name: 'ReaderWorkspace', query: { view: 'bookshelf' } }
    : readerLocation(current))
  const items: WorkspaceMenuItem[] = [
    { id: 'file', label: '文件', children: [{ id: 'shelf', label: '打开书架' }] },
    { id: 'settings', label: '设置', children: [
      { id: 'open-settings', label: '打开设置' },
      { id: 'theme', label: '阅读主题', children: LIBRARY_READER_THEME_OPTIONS.map(theme => ({
        id: `theme:${theme.value}`, label: `${theme.value === snapshot.theme ? '✓ ' : ''}${theme.label}`,
      })) },
    ] },
    { id: 'window', label: '窗口', children: [
      { id: 'immersive', label: '沉浸式全屏', disabled: snapshot.shelfActive || snapshot.settingsActive || !snapshot.active },
      ...snapshot.windowItems,
      { id: 'open-standalone', label: '单独打开本页' },
    ] },
  ]

  function select(id: string) {
    if (id === 'immersive') { void enterImmersion(); return }
    if (content.windowCommand(id)) return
    if (id === 'shelf') content.workspace.openShelf()
    else if (id === 'open-settings') content.workspace.openSettings()
    else if (id === 'open-standalone') window.open(withUiLevel(pageHref, 1), '_blank', 'noopener,noreferrer')
    else {
      const theme = LIBRARY_READER_THEME_OPTIONS.find(option => id === `theme:${option.value}`)
      if (theme) content.setTheme(theme.value)
    }
  }

  return <WorkspaceMenuView items={items} hidden={hidden} onSelect={select} />
}
