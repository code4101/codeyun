import React, { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { NoteEditorHeaderTargets, NoteEditorToolTargets } from '../noteEditorHeader'
import { notePropertyColumns } from '../notePropertyLayout'
import { NOTE_PROGRESS_HELP } from '../noteProgress'
import { SharedNoteBody, type SharedNoteBodyProps } from '../body-tools/SharedNoteBody'
import { NoteEditorTitle, type NoteEditorTitleProps } from './NoteEditorTitle'
import { NoteScalarFields, NoteProgressField, type NoteScalarFieldsProps, type NoteProgressFieldProps } from './NotePropertyFields'
import { NoteFormSelector, type NoteFormSelectorProps } from './NoteFormSelector'
import { NoteCategorySelector, type NoteCategorySelectorProps } from './NoteCategorySelector'
import { NoteCustomFields, type NoteCustomFieldsProps } from './NoteCustomFields'
import { NoteHistory, type NoteHistoryEntry } from './NoteHistory'
import './sharedNoteEditorView.css'

export type EditorSlot = 'actions' | 'meta-actions'
type NoteProperties = {
  scalar: NoteScalarFieldsProps
  form: NoteFormSelectorProps
  category: NoteCategorySelectorProps
  progress: NoteProgressFieldProps
  addField?: () => void
}

export interface SharedNoteEditorViewModel {
  loading: boolean
  emptyText?: string
  layout: 'fill' | 'flow'
  presentation: boolean
  reading: boolean
  headerTargets?: NoteEditorHeaderTargets
  toolTargets?: NoteEditorToolTargets
  handleShortcut: (event: KeyboardEvent) => void
  body?: SharedNoteBodyProps
  title?: NoteEditorTitleProps
  properties?: NoteProperties
  customFields?: NoteCustomFieldsProps
  history?: readonly NoteHistoryEntry[]
}

function atTarget(target: HTMLElement | null | undefined, content: ReactNode) {
  if (!content) return null
  return target ? createPortal(content, target) : content
}

export function SharedNoteEditorView({ model, outlet }: {
  model: SharedNoteEditorViewModel
  outlet: (name: EditorSlot) => ReactNode
}) {
  const { loading, emptyText, layout, title, presentation, reading, headerTargets, toolTargets, body,
    properties, customFields, history, handleShortcut } = model
  const external = Boolean(headerTargets?.title && headerTargets?.actions)
  const actions = title && outlet('actions')
  const meta = title && (toolTargets ? toolTargets.utilities : properties) && outlet('meta-actions')

  return <div className={`shared-note-editor is-${layout}${presentation ? ' is-readonly-presentation' : ''}${reading ? ' is-body-reading' : ''}${external ? ' has-workspace-header' : ''}`}
    onKeyDownCapture={event => {
      if (!event.currentTarget.contains(event.target as Node)) return
      handleShortcut(event.nativeEvent)
      if (event.nativeEvent.cancelBubble) event.stopPropagation()
    }}>
    {loading ? <div className="state-line" role="status">加载内容中...</div>
      : !body ? <div className="state-block">{emptyText || '未选择内容'}</div>
        : <div className={`panel-content is-${layout}`}>
          {title && <div className={`editor-header${external ? ' is-header-external' : ''}${properties ? ' has-properties' : ''}`}>
            {atTarget(headerTargets?.title, <NoteEditorTitle {...title} />)}
            {atTarget(headerTargets?.actions, actions && <div className="header-row editor-actions-row note-editor-actions">
              <div className="title-actions-group">{actions}</div>
            </div>)}
            {properties && <NoteEditorProperties view={properties} />}
            {atTarget(toolTargets?.utilities, meta && <div className={`meta-actions-slot${toolTargets ? ' is-tool' : ''}`}>{meta}</div>)}
            {customFields && <NoteCustomFields {...customFields} />}
            {atTarget(toolTargets?.utilities, history && <NoteHistory entries={history} docked={Boolean(toolTargets)} />)}
          </div>}
          <SharedNoteBody {...body} />
        </div>}
  </div>
}

function NoteEditorProperties({ view }: { view: NoteProperties }) {
  const grid = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [tracks, setTracks] = useState('minmax(0, max-content)')
  const [propertyMenu, setPropertyMenu] = useState<{ x: number; y: number } | null>(null)
  useLayoutEffect(() => {
    const element = grid.current
    if (!element) return
    const fields = Array.from(element.children)
    function update() {
      if (!element?.clientWidth) return
      const gap = parseFloat(getComputedStyle(element).columnGap) || 0
      const widths = fields.map(field => {
        const parts = Array.from(field.children).filter(child => {
          const style = getComputedStyle(child)
          return child.getBoundingClientRect().width > 0 && style.position !== 'absolute' && style.position !== 'fixed'
        })
        return parts.reduce((sum, child) => sum + child.getBoundingClientRect().width, 0)
          + Math.max(0, parts.length - 1) * (parseFloat(getComputedStyle(field).columnGap) || 0)
      })
      const columns = notePropertyColumns(widths, element.clientWidth, gap)
      const minimums = new Array<number>(columns).fill(0)
      widths.forEach((width, index) => { const column = index % columns; minimums[column] = Math.max(minimums[column]!, width) })
      setTracks(minimums.map(width => `minmax(min(${width}px, 100%), max-content)`).join(' '))
    }
    const observer = new ResizeObserver(update)
    for (const field of [element, ...fields, ...fields.flatMap(field => [...field.children])]) observer.observe(field)
    update()
    return () => observer.disconnect()
  }, [])
  useLayoutEffect(() => {
    const element = menu.current
    if (!propertyMenu || !element) return
    element.style.left = `${Math.max(8, Math.min(propertyMenu.x, window.innerWidth - element.offsetWidth - 8))}px`
    element.style.top = `${Math.max(8, Math.min(propertyMenu.y, window.innerHeight - element.offsetHeight - 8))}px`
    element.querySelector<HTMLButtonElement>('button')?.focus({ preventScroll: true })
  }, [propertyMenu])
  useEffect(() => {
    if (!propertyMenu) return
    const dismiss = () => setPropertyMenu(null)
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && menu.current?.contains(event.target)) return
      dismiss()
    }
    window.addEventListener('pointerdown', outside, true)
    window.addEventListener('resize', dismiss)
    window.addEventListener('scroll', dismiss, true)
    window.addEventListener('blur', dismiss)
    return () => {
      window.removeEventListener('pointerdown', outside, true)
      window.removeEventListener('resize', dismiss)
      window.removeEventListener('scroll', dismiss, true)
      window.removeEventListener('blur', dismiss)
    }
  }, [propertyMenu])
  useEffect(() => { setPropertyMenu(null) }, [view.scalar.identity])

  function openPropertyMenu(event: React.MouseEvent<HTMLDivElement>) {
    if (!view.addField) return
    if (event.target instanceof Element && event.target.closest('input, textarea, select, [contenteditable="true"]')) return
    event.preventDefault()
    setPropertyMenu({ x: event.clientX, y: event.clientY })
  }

  return <>
    <div ref={grid} className="header-row secondary-row property-grid" style={{ gridTemplateColumns: tracks }}
      title={view.addField ? '右键添加自定义属性' : undefined} onContextMenu={openPropertyMenu}>
      <NoteScalarFields {...view.scalar} />
      <div className="property-field category-field"><NoteCategorySelector {...view.category} /></div>
      <div className="property-field form-field"><NoteFormSelector {...view.form} /></div>
      <div className="inline-control property-field progress-control">
        <span className="label" title={NOTE_PROGRESS_HELP}>进度:</span>
        <span className="progress-expr-input"><NoteProgressField {...view.progress} /></span>
      </div>
      {view.scalar.readonly && <span className="status-readonly">只读</span>}
    </div>
    {propertyMenu && createPortal(<div ref={menu} className="note-property-context-menu" role="menu" aria-label="笔记属性操作"
      style={{ left: propertyMenu.x, top: propertyMenu.y }} onContextMenu={event => event.preventDefault()}
      onKeyDown={event => { if (event.key === 'Escape') { event.preventDefault(); setPropertyMenu(null) } }}>
      <button type="button" role="menuitem" onClick={() => { setPropertyMenu(null); view.addField?.() }}>添加自定义属性</button>
    </div>, document.body)}
  </>
}
