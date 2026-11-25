import '@wangeditor/editor/dist/css/style.css'
import React, { forwardRef, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { useHtmlNoteEditor, type HtmlNoteEditorHandle } from './useHtmlNoteEditor'
import { ImageMergeDialog } from './ImageMergeDialog'
import { mountHorizontalToolbar } from '../horizontalToolbar'
import './htmlNoteEditor.css'

export type { HtmlNoteEditorHandle } from './useHtmlNoteEditor'

export interface HtmlNoteEditorOptions {
  modelValue?: string
  mode?: string
  readOnly?: boolean
  showToolbar?: boolean
  autoFocusOnEmpty?: boolean
  embedded?: boolean
  minHeight?: number
  layout?: string
  showWrapToggle?: boolean
}

export type HtmlEditorNotice = { kind: 'success' | 'warning' | 'error' | 'info'; message: string }

interface Props extends HtmlNoteEditorOptions {
  onChange?: (html: string) => void
  onNotice?: (notice: HtmlEditorNotice) => void
}

const wrapKey = 'codeyun.noteEditor.autoWrap'
function loadWrapPreference() {
  try { return localStorage.getItem(wrapKey) !== '0' } catch { return true }
}

/** The host owns persistence. WangEditor owns the editable DOM and its selection. */
export const HtmlNoteEditor = forwardRef<HtmlNoteEditorHandle, Props>(function HtmlNoteEditor({
  modelValue = '', mode = 'default', readOnly = false, showToolbar = true, autoFocusOnEmpty = true,
  embedded = false, minHeight, layout = 'fill', showWrapToggle = false, onChange, onNotice,
}, ref) {
  const container = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const toolbar = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const filePicker = useRef<HTMLInputElement>(null)
  const [wrap, setWrap] = useState(loadWrapPreference)
  const [notice, setNotice] = useState<HtmlEditorNotice>()
  const [mergeSources, setMergeSources] = useState<string[] | null>(null)
  const richTools = showToolbar && !readOnly
  const toolsVisible = richTools || showWrapToggle
  const editor = useHtmlNoteEditor({
    content, menu, modelValue, mode, readOnly, autoFocusOnEmpty, richTools, onChange,
    onNotice: onNotice ?? setNotice, onMerge: setMergeSources,
  })
  useImperativeHandle(ref, () => editor.handle, [editor.handle])
  useLayoutEffect(() => {
    if (toolsVisible && toolbar.current) return mountHorizontalToolbar(toolbar.current)
  }, [toolsVisible])
  useEffect(() => {
    try { localStorage.setItem(wrapKey, wrap ? '1' : '0') } catch { /* storage is optional */ }
  }, [wrap])
  useEffect(() => { if (readOnly) setMergeSources(null) }, [readOnly])

  const style = layout === 'flow' && typeof minHeight === 'number' && minHeight > 0 ? {
    '--editor-flow-min-height': `${minHeight}px`, '--editor-content-min-height': `${minHeight}px`,
    '--editor-text-min-height': `${minHeight}px`,
  } as CSSProperties : undefined
  return <div ref={container} className={`html-note-editor editor-container is-${layout}${embedded ? ' is-embedded' : ''}`}
    style={style} onClick={event => {
      const target = event.target
      if (!readOnly && target instanceof Element && (target === container.current || target.closest('.w-e-text-container'))) {
        editor.focusIfInactive()
      }
    }}>
    <div ref={toolbar} className="editor-toolbar-row horizontal-toolbar" role="toolbar" aria-label="编辑工具" hidden={!toolsVisible}>
      <div ref={menu} className="editor-toolbar" hidden={!richTools} />
      {richTools && <>
        <button type="button" className="attachment-upload-button" title="上传附件并插入链接" disabled={editor.uploading}
          onClick={() => filePicker.current?.click()}>{editor.uploading ? '上传中…' : '附件'}</button>
        <input ref={filePicker} className="attachment-input" type="file" multiple aria-label="选择附件"
          onChange={event => {
            const files = Array.from(event.currentTarget.files ?? [])
            event.currentTarget.value = ''
            void editor.uploadAttachments(files)
          }} />
      </>}
      {showWrapToggle && <label className="auto-wrap-toggle" title={wrap ? '长行会在编辑区内自动换行' : '长行保持单行，用横向滚动查看'}>
        <input type="checkbox" checked={wrap} onChange={event => setWrap(event.currentTarget.checked)} />自动换行
      </label>}
    </div>
    <div ref={content} className={`editor-content-area is-${layout}${wrap ? '' : ' is-no-wrap'}`} />
    {notice && <p className="html-editor-notice" role={notice.kind === 'error' ? 'alert' : 'status'}>{notice.message}</p>}
    {!readOnly && mergeSources && <ImageMergeDialog sources={mergeSources} onClose={() => setMergeSources(null)}
      onInsert={url => { editor.insertMergedImage(url); setMergeSources(null) }} />}
  </div>
})
