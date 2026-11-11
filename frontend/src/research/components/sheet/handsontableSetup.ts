// 迁自 CodeYun 的 Handsontable 按需注册：只注册通用表格用到的插件与中文语言包，随表格组件懒加载。
import { AutoColumnSize } from 'handsontable/plugins/autoColumnSize'
import { Autofill } from 'handsontable/plugins/autofill'
import { ColumnSorting } from 'handsontable/plugins/columnSorting'
import { ContextMenu } from 'handsontable/plugins/contextMenu'
import { CopyPaste } from 'handsontable/plugins/copyPaste'
import { DragToScroll } from 'handsontable/plugins/dragToScroll'
import { DropdownMenu } from 'handsontable/plugins/dropdownMenu'
import { Filters } from 'handsontable/plugins/filters'
import { HiddenColumns } from 'handsontable/plugins/hiddenColumns'
import { HiddenRows } from 'handsontable/plugins/hiddenRows'
import { ManualColumnMove } from 'handsontable/plugins/manualColumnMove'
import { ManualColumnResize } from 'handsontable/plugins/manualColumnResize'
import { ManualRowResize } from 'handsontable/plugins/manualRowResize'
import { StretchColumns } from 'handsontable/plugins/stretchColumns'
import { UndoRedo } from 'handsontable/plugins/undoRedo'
import { registerPlugin } from 'handsontable/plugins/registry'
import { CheckboxCellType } from 'handsontable/cellTypes/checkboxType'
import { registerCellType } from 'handsontable/cellTypes/registry'
import { registerLanguageDictionary } from 'handsontable/i18n/registry'
import zhCN from 'handsontable/i18n/languages/zh-CN'

let registered = false

// 改动插件列表时同步 vite.config.ts 的 optimizeDeps.include，免得开发时切页重新预构建。
export function registerSheetHandsontableModules() {
  if (registered) return
  registered = true
  for (const plugin of [AutoColumnSize, Autofill, ColumnSorting, ContextMenu, CopyPaste, DragToScroll, DropdownMenu, Filters, HiddenColumns, HiddenRows, ManualColumnMove, ManualColumnResize, ManualRowResize, StretchColumns, UndoRedo]) {
    registerPlugin(plugin)
  }
  // 筛选插件依赖：按值筛选的勾选列表用 checkbox 单元格
  registerCellType(CheckboxCellType)
  registerLanguageDictionary(zhCN)
}
