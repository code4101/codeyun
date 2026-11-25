export type ColumnMarkerStyle = 'letters' | 'numbers'
export type RowMarkerNumbering = 'page' | 'global'
export type RowMarkerOrigin = 'data' | 'sheet' | 'sheet_zero'
export type ColumnNoteDisplayMode = 'none' | 'hover' | 'row'
export type SheetHeightMode = 'fill' | 'content'
export type SheetMobileDefaultView = 'sheet' | 'lookup'

export type SheetViewSettings = {
  show_row_numbers?: boolean
  row_marker_numbering?: RowMarkerNumbering
  row_marker_origin?: RowMarkerOrigin
  show_column_markers?: boolean
  column_marker_style?: ColumnMarkerStyle
  column_note_display?: ColumnNoteDisplayMode
  height_mode?: SheetHeightMode
  mobile_default_view?: SheetMobileDefaultView
  frozen_row_count?: number
  frozen_column_count?: number
  pagination?: {
    enabled?: boolean
    page_size?: number
  }
}
