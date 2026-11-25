import React from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { GraphWorkspaceChrome } from './workspaceChrome'

export function GraphMenu({ items, busy, select, refresh }: GraphWorkspaceChrome) {
  return <WorkspaceMenuView items={items} disabled={busy} onSelect={select} onRefresh={refresh} />
}
