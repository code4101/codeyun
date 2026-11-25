import React, { lazy, Suspense, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import DOMPurify from 'dompurify'
import type { NoteCustomFieldItem, NoteCustomFieldStoredValue, NoteCustomFieldType } from '../noteAutoSave'
import { useControlledSortable } from '@/utils/useControlledSortable'
import './noteCustomFields.css'

export interface InheritedNoteField {
  type: NoteCustomFieldType
  value: NoteCustomFieldStoredValue
}

export interface NoteCustomFieldsProps {
  identity: string
  items: readonly NoteCustomFieldItem[]
  direct: Readonly<Record<string, InheritedNoteField>>
  ancestors: Readonly<Record<string, InheritedNoteField>>
  readonly: boolean
  collapsed: boolean
  showHistory: boolean
  historyOpen: boolean
  add(): void
  toggle(): void
  toggleHistory(): void
  beginEdit(): void
  endEdit(): void
  rename(id: string, value: string): void
  setType(id: string, value: NoteCustomFieldType): void
  setValue(id: string, value: string | boolean): void
  remove(id: string): void
  adopt(key: string): void
  reorder(fromId: string, toId: string): void
}

const HtmlEditor = lazy(() => import('@/components/rich-text/HtmlNoteEditor').then(({ HtmlNoteEditor }) => ({ default: HtmlNoteEditor })))
const fieldTypes: Record<NoteCustomFieldType, string> = { string: '文本', richtext: '富文本', number: '数值', boolean: '布尔' }
const emptyRichText = new Set(['', '<p><br></p>', '<p></p>'])
const minWidth = 96, maxWidth = 360
const clampWidth = (width: number) => Math.max(minWidth, Math.min(maxWidth, Math.round(width)))

function measureKeyWidth(keys: string[]) {
  if (typeof document === 'undefined') return minWidth
  const context = document.createElement('canvas').getContext('2d')
  if (!context) return minWidth
  const font = getComputedStyle(document.body)
  context.font = `${font.fontSize || '14px'} ${font.fontFamily || 'sans-serif'}`
  const longest = keys.reduce((width, key) => Math.max(width, context.measureText(key.trim()).width), 0)
  return clampWidth(longest + 32)
}

export function NoteCustomFields(props: NoteCustomFieldsProps) {
  const { items, direct, ancestors, readonly, collapsed, showHistory, historyOpen } = props
  const ownList = useRef<HTMLDivElement>(null)
  const drag = useRef<{ pointer: number; x: number; width: number } | null>(null)
  const [manualWidth, setManualWidth] = useState<number | null>(null)
  const autoWidth = useMemo(() => measureKeyWidth([...items.map(item => item.key), ...Object.keys(direct), ...Object.keys(ancestors)]), [items, direct, ancestors])
  const width = manualWidth ?? autoWidth
  const inherited = Object.keys(direct).length + Object.keys(ancestors).length
  const count = items.length + inherited
  function reorder(from: number, to: number) {
    if (readonly || from === to || !items[from] || !items[to]) return
    props.reorder(items[from]!.localId, items[to]!.localId)
  }
  useControlledSortable(ownList, !readonly && !collapsed && items.length > 1,
    '.own-field', reorder, 'custom-field-sortable-ghost')

  function startResize(event: PointerEvent<HTMLButtonElement>) {
    if (event.button !== 0) return
    event.preventDefault()
    drag.current = { pointer: event.pointerId, x: event.clientX, width }
    event.currentTarget.setPointerCapture(event.pointerId)
  }

  return <section className={`custom-fields-row${collapsed ? ' is-collapsed' : ''}${count ? '' : ' is-empty'}`} aria-label="自定义属性">
    <div className="custom-fields-label">
      {count > 0 && <div className="custom-fields-main">
        <button type="button" className="custom-fields-toggle" aria-expanded={!collapsed} onClick={props.toggle}>
          <span aria-hidden="true">{collapsed ? '›' : '⌄'}</span><span>自定义属性</span>
          <span className="custom-fields-count">{count} 项{inherited ? `，含继承 ${inherited}` : ''}</span>
        </button>
        <button type="button" className="field-action-btn add-custom-field" disabled={readonly}
          aria-label="添加自定义属性" title="添加自定义属性" onClick={props.add}>+</button>
      </div>}
      {showHistory && <button type="button" className="custom-fields-history" aria-pressed={historyOpen}
        onClick={props.toggleHistory}>操作日志</button>}
    </div>
    <div className="custom-fields-container" hidden={count === 0 || collapsed} style={{ '--custom-field-key-width': `${width}px` } as CSSProperties}>
      <div ref={ownList} className="custom-fields-list">
        {items.map((item, index) => <div key={item.localId} className={`custom-field-item own-field${item.type === 'richtext' ? ' is-richtext-field' : ''}`}>
          <button type="button" className="sortable-order-handle" disabled={readonly || items.length < 2}
            title="拖动排序，也可用上下方向键" aria-label={`调整属性「${item.key || index + 1}」的顺序`}
            onKeyDown={event => {
              if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
              event.preventDefault()
              reorder(index, index + (event.key === 'ArrowUp' ? -1 : 1))
            }}>⠿</button>
          <FieldText className="field-key" placeholder="Key" label={`属性名称 ${index + 1}`}
            value={item.key} props={props} change={value => props.rename(item.localId, value)} />
          <button type="button" className="field-width-resizer" role="separator" aria-label="调整名称列宽度"
            aria-orientation="vertical" aria-valuemin={minWidth} aria-valuemax={maxWidth} aria-valuenow={width}
            title="拖拽调整名称列宽度，双击恢复自动宽度" onPointerDown={startResize}
            onPointerMove={event => {
              const active = drag.current
              if (active?.pointer === event.pointerId) setManualWidth(clampWidth(active.width + event.clientX - active.x))
            }} onLostPointerCapture={() => { drag.current = null }} onDoubleClick={() => setManualWidth(null)}
            onKeyDown={event => {
              if (event.key === 'Home') { event.preventDefault(); setManualWidth(null) }
              if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
                event.preventDefault(); setManualWidth(clampWidth(width + (event.key === 'ArrowRight' ? 8 : -8)))
              }
            }} />
          <OwnField item={item} index={index} props={props} />
        </div>)}
      </div>
      {Object.entries(direct).map(([key, field]) => <InheritedField key={`parent:${key}`} name={key} field={field} props={props} />)}
      {Object.entries(ancestors).map(([key, field]) => <InheritedField key={`ancestor:${key}`} name={key} field={field} ancestor props={props} />)}
    </div>
  </section>
}

function FieldText({ value, label, className, placeholder, multiline, numeric, change, props }: {
  value: string
  label: string
  className: string
  placeholder?: string
  multiline?: boolean
  numeric?: boolean
  change: (value: string) => void
  props: Pick<NoteCustomFieldsProps, 'readonly' | 'beginEdit' | 'endEdit'>
}) {
  const [draft, setDraft] = useState(value)
  useLayoutEffect(() => setDraft(value), [value])
  const common = {
    value: draft, className, placeholder, 'aria-label': label, readOnly: props.readonly,
    onFocus: props.beginEdit, onBlur: props.endEdit,
    onChange(event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) {
      const next = event.currentTarget.value
      setDraft(next)
      change(next)
    },
  }
  return multiline ? <textarea rows={1} {...common} /> : <input type="text" inputMode={numeric ? 'decimal' : undefined} {...common} />
}

function OwnField({ item, index, props }: { item: NoteCustomFieldItem; index: number; props: NoteCustomFieldsProps }) {
  const { localId, type, value } = item
  const change = (value: string | boolean) => props.setValue(localId, value)
  return <>
    <select className="field-type-select" aria-label={`属性类型 ${index + 1}`} value={type} disabled={props.readonly}
      onChange={event => props.setType(localId, event.currentTarget.value as NoteCustomFieldType)}>
      {Object.entries(fieldTypes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
    </select>
    <div className="field-value-container">
      {type === 'boolean' ? <input type="checkbox" role="switch" checked={Boolean(value)} aria-label={`属性值 ${index + 1}`}
        disabled={props.readonly} onChange={event => change(event.currentTarget.checked)} />
        : type === 'richtext' ? <div className="field-richtext-editor">
          <Suspense fallback={<span role="status">加载编辑器…</span>}>
            <HtmlEditor modelValue={String(value)} layout="flow" readOnly={props.readonly} showToolbar={false}
              autoFocusOnEmpty={false} minHeight={84} onChange={change} />
          </Suspense>
        </div> : <FieldText label={`属性值 ${index + 1}`} className="field-value" value={String(value)}
          multiline={type === 'string'} numeric={type === 'number'} props={props} change={change} />}
    </div>
    <button type="button" className="field-action-btn remove-field" disabled={props.readonly} onClick={() => props.remove(localId)}
      aria-label={`删除属性「${item.key || index + 1}」`}>×</button>
  </>
}

function InheritedField({ name, field, ancestor, props }: {
  name: string; field: InheritedNoteField; ancestor?: boolean; props: NoteCustomFieldsProps
}) {
  const html = field.type === 'richtext' ? DOMPurify.sanitize(String(field.value ?? '')) : null
  return <div className={`custom-field-item inherited-field${html !== null ? ' is-richtext-field' : ''}${ancestor ? ' ancestor-field' : ''}`}>
    <span className={`inherited-indicator${ancestor ? ' ancestor' : ''}`} title={ancestor ? '继承自祖先节点' : '继承自父节点'}>{ancestor ? '祖' : '父'}</span>
    <span className="field-key-read" title={name}>{name}</span>
    <span className="field-width-resizer-spacer" aria-hidden="true" />
    <span className="field-type-read">{fieldTypes[field.type]}</span>
    <div className="field-value-container">
      {html === null ? <span className="field-value-read">{typeof field.value === 'boolean' ? (field.value ? 'True' : 'False') : String(field.value)}</span>
        : emptyRichText.has(html.trim()) ? <p className="field-richtext-empty">空</p>
        : <div className="field-value-richtext-read" dangerouslySetInnerHTML={{ __html: html }} />}
    </div>
    <button type="button" className="field-action-btn" disabled={props.readonly} onClick={() => props.adopt(name)}
      aria-label={`复制继承属性「${name}」`}>+</button>
  </div>
}
