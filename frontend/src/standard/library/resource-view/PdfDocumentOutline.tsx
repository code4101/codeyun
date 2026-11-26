import React, { useSyncExternalStore, type ComponentProps } from 'react'
import { PdfOutlinePanel } from './PdfOutlinePanel'
import type { PdfOutlineSession } from './pdfOutlineSession'

export function PdfDocumentOutline({ session, ...view }: { session: PdfOutlineSession } & Omit<ComponentProps<typeof PdfOutlinePanel>,
  'entries' | 'canEdit' | 'busy' | 'error' | 'onReload' | 'onSave'>) {
  const { entries, canEdit, busy, error } = useSyncExternalStore(session.subscribe, session.getSnapshot)
  return <PdfOutlinePanel {...view} entries={entries} canEdit={canEdit} busy={busy} error={error}
    onReload={session.reload} onSave={session.save} />
}
