import React, { useRef } from 'react'
import { createRoot } from 'react-dom/client'
import { StandardColorPicker } from '@/features/color-tools/components/StandardColorPicker'
import './sheetRichTextToolbar.css'

type Format = 'bold' | 'italic' | 'underline'
type ColorField = 'text_color' | 'background_color'

export interface SheetRichTextToolbarProps {
  x: number
  y: number
  colors: Record<ColorField, string>
  activeColor: ColorField | null
  applyFormat: (format: Format) => void
  applyCurrentColor: (field: ColorField) => void
  changeColor: (field: ColorField, color: string) => void
  changeColorPicker: (field: ColorField, open: boolean) => void
  clear: () => void
}

const formats = [
  ['bold', 'B', '加粗', 'is-strong'],
  ['italic', 'I', '斜体', 'is-italic'],
  ['underline', 'U', '下划线', 'is-underline'],
] as const
const colorFields = [
  ['text_color', 'A', '文字颜色'],
  ['background_color', '▰', '背景高亮'],
] as const
const button = 'sheet-rich-text-inline-button'

function SheetRichTextToolbar({
  x, y, colors, activeColor, applyFormat, applyCurrentColor, changeColor, changeColorPicker, clear,
}: SheetRichTextToolbarProps) {
  const toolbar = useRef<HTMLDivElement>(null)
  return <div ref={toolbar} className="sheet-rich-text-inline-toolbar" style={{ left: x, top: y }}
    role="toolbar" aria-label="富文本格式"
    onMouseDown={event => {
      // Toolbar clicks must leave the cell editor's selection intact.
      if (event.target instanceof Element && !event.target.closest('.react-color-picker')) {
        event.preventDefault()
      }
      event.stopPropagation()
    }}
    onContextMenu={event => { event.preventDefault(); event.stopPropagation() }}>
    {formats.map(([format, caption, label, className]) => <button key={format} type="button"
      className={`${button} ${className}`} title={label} aria-label={label} onClick={() => applyFormat(format)}>{caption}</button>)}
    {colorFields.map(([field, caption, label]) => <span key={field}
      className={`sheet-rich-text-inline-split${activeColor === field ? ' is-open' : ''}`}>
      <button type="button" className={`${button} sheet-rich-text-inline-color-main is-color`}
        title={`应用${label}`} aria-label={`应用${label}`} onClick={() => applyCurrentColor(field)}>
        <span>{caption}</span><span className="sheet-rich-text-inline-color-bar" style={{ backgroundColor: colors[field] }} />
      </button>
      <StandardColorPicker className={`${button} sheet-rich-text-inline-color-menu`}
        label={`选择${label}`} title={`选择${label}`} value={colors[field]} portalContainer={toolbar}
        open={activeColor === field} onOpenChange={open => changeColorPicker(field, open)}
        onChange={color => changeColor(field, color)}>
        <span aria-hidden="true">⌄</span>
      </StandardColorPicker>
    </span>)}
    <button type="button" className="sheet-rich-text-inline-clear" title="清除选区格式"
      aria-label="清除选区格式" onClick={clear}>清除</button>
  </div>
}

export function mountSheetRichTextToolbar(host: HTMLElement) {
  const root = createRoot(host)
  return {
    render: (props: SheetRichTextToolbarProps) => root.render(<SheetRichTextToolbar {...props} />),
    dispose: () => root.unmount(),
  }
}
