import React from 'react'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'

export function GraphMenu({ items, busy, select, refresh }: {
  items: WorkspaceMenuItem[]; busy: boolean; select: (id: string) => void; refresh: () => void
}) {
  return <WorkspaceMenuView items={items} disabled={busy} onSelect={select} onRefresh={refresh} />
}
