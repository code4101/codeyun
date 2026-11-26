import React, { type ComponentProps } from 'react'
import { createRoot } from 'react-dom/client'
import { WorkbookAccessDialog } from '../sheets-manager/WorkbookAccessDialog'
import { SheetSettingsDialog, type SheetSettingsDialogProps } from './SheetSettingsDialog'
import '../sheets-manager/workbookWorkspace.css'

export type SheetWorkspaceDialogs = {
  settings: SheetSettingsDialogProps | null
  access: ComponentProps<typeof WorkbookAccessDialog> | null
}

/** Hosts the React dialogs while existing consumers still mount the Vue grid. */
export function mountSheetWorkspaceDialogs() {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  return {
    render({ settings, access }: SheetWorkspaceDialogs) {
      root.render(<>
        {settings && <SheetSettingsDialog {...settings} />}
        {access && <WorkbookAccessDialog key={access.target.id} {...access} />}
      </>)
    },
    dispose() {
      root.unmount()
      host.remove()
    },
  }
}
