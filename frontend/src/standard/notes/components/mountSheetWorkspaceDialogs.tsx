import React, { type ComponentProps } from 'react'
import { createRoot } from 'react-dom/client'
import { WorkbookAccessDialog } from '../sheets-manager/WorkbookAccessDialog'
import { SheetSettingsDialog, type SheetSettingsDialogProps } from './SheetSettingsDialog'
import { SheetDefinedNamesDialog, type SheetDefinedNamesDialogProps } from './SheetDefinedNamesDialog'
import { SheetCellLinkDialog, type SheetCellLinkDialogProps } from './SheetCellDialogs'
import { SheetExcelImportDialog, type SheetExcelImportDialogProps } from './SheetExcelImportDialog'
import { SheetRowDetailDialog, type SheetRowDetailDialogProps } from './SheetRowDetailDialog'
import { SheetFormatDialog, type SheetFormatDialogProps } from './SheetFormatDialog'
import { SheetUserMatchDialog, type SheetUserMatchDialogProps } from './SheetUserMatchDialog'
import '../sheets-manager/workbookWorkspace.css'

export type SheetWorkspaceDialogs = {
  settings: SheetSettingsDialogProps | null
  access: ComponentProps<typeof WorkbookAccessDialog> | null
  names: SheetDefinedNamesDialogProps | null
  link: SheetCellLinkDialogProps | null
  excelImport: SheetExcelImportDialogProps | null
  rowDetail: SheetRowDetailDialogProps | null
  columnSettings: SheetFormatDialogProps | null
  cellStyle: SheetFormatDialogProps | null
  userMatch: SheetUserMatchDialogProps | null
}

/** Hosts the React dialogs while existing consumers still mount the Vue grid. */
export function mountSheetWorkspaceDialogs() {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  return {
    render({ settings, access, names, link, excelImport, rowDetail, columnSettings, cellStyle, userMatch }: SheetWorkspaceDialogs) {
      root.render(<>
        {settings && <SheetSettingsDialog {...settings} />}
        {access && <WorkbookAccessDialog key={access.target.id} {...access} />}
        {names && <SheetDefinedNamesDialog {...names} />}
        {link && <SheetCellLinkDialog {...link} />}
        {excelImport && <SheetExcelImportDialog {...excelImport} />}
        {rowDetail && <SheetRowDetailDialog {...rowDetail} />}
        {columnSettings && <SheetFormatDialog {...columnSettings} />}
        {cellStyle && <SheetFormatDialog {...cellStyle} />}
        {userMatch && <SheetUserMatchDialog {...userMatch} />}
      </>)
    },
    dispose() {
      root.unmount()
      host.remove()
    },
  }
}
