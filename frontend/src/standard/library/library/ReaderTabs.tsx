import React, { useLayoutEffect, useRef } from 'react'
import { TabRecency } from '@/lib/lingnet/workbench/tabRecency'
import { EditorTabsView } from '@/components/editor-workspace/EditorTabsView'
import { readerFileTitle } from './readerFileTitle'
import { readerTabKey } from './readerWorkspaceState'
import type { ReaderContent, ReaderSnapshot } from './readerWorkspaceView'

export function readerViews(snapshot: ReaderSnapshot) {
  const tabs = snapshot.tabs.map(tab => ({
    id: readerTabKey(tab),
    title: readerFileTitle(tab.title || tab.id, '', tab.kind === 'pdf' ? 'pdf' : ''),
  }))
  if (snapshot.shelfOpen) tabs.unshift({ id: 'view:bookshelf', title: '书架' })
  if (snapshot.settingsOpen) tabs.push({ id: 'view:settings', title: '设置' })
  const active = snapshot.shelfActive ? 'view:bookshelf' : snapshot.settingsActive ? 'view:settings' : snapshot.active
  return { tabs, active }
}

export function useReaderTabLimit(content: ReaderContent, { tabs, active }: ReturnType<typeof readerViews>) {
  const recency = useRef(new TabRecency())
  useLayoutEffect(() => {
    recency.current.sync(tabs, active)
    const victim = recency.current.victim(tabs, active)
    if (victim) void content.workspace.closeTab(victim)
  }, [content, tabs, active])
}

export function ReaderTabs({ tabs, active, visible, content }: ReturnType<typeof readerViews> & { visible: boolean; content: ReaderContent }) {
  const { workspace } = content
  return <div className="editor-tab-strip" hidden={!visible}>
    <EditorTabsView tabs={tabs} active={active} visible={visible} label="工作区视图"
      onActivate={id => { void workspace.activateTab(id) }}
      onClose={id => { void workspace.closeTab(id) }}
      onMove={(key, before) => {
        if (key === 'view:bookshelf') return
        const firstBook = workspace.getSnapshot().state.tabs[0]
        void workspace.command({ action: 'move', key,
          before: before === 'view:bookshelf' && firstBook ? readerTabKey(firstBook) : before })
      }} />
  </div>
}
