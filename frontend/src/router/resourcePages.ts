import type { AppPageDefinition } from './pageRegistryTypes'

/** Shared links delegate object permissions to the resource API, including for anonymous viewers. */
export const resourcePages: AppPageDefinition[] = [
  ...([
    ['/workbook/:workbookId', 'PublicWorkbookResource', 1],
    ['/sheet/:sheetId', 'PublicSheetResource', 1],
    ['/kq5034/workbook/:workbookId', 'IndependentAttendanceWorkbookResource', 0],
    ['/kq5034/sheet/:sheetId', 'IndependentAttendanceSheetResource', 0],
  ] as const).map(([canonicalPath, routeName, defaultUi]) => ({
    canonicalPath, routeName, defaultUi, pageLayout: 'workspace' as const, supportsContentOnly: true,
    skipFeatureAccess: true, menuPath: null,
    react: canonicalPath.endsWith('/:sheetId')
      ? () => import('@/standard/notes/resource-view/SheetResourceRoute')
      : () => import('@/standard/notes/resource-view/WorkbookResourceRoute'),
  })),
  {
    canonicalPath: '/doc/:noteId', routeName: 'NoteDocResource', defaultUi: 1, pageLayout: 'workspace',
    skipFeatureAccess: true, menuPath: null, react: () => import('@/standard/notes/doc-view/DocumentRoute'),
  },
  {
    canonicalPath: '/fanxiu-resource/:resourceType/:resourceId', routeName: 'FanxiuResource', defaultUi: 1,
    skipFeatureAccess: true, menuPath: null, react: () => import('@/standard/fanxiu/resource-view/route'),
  },
]
