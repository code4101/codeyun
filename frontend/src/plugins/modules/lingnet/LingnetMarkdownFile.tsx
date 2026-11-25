import React, { forwardRef, lazy, Suspense, useEffect, useImperativeHandle, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import MarkdownContent from './LingnetHelpContent'
import './lingnetMarkdownFile.css'

const Editor = lazy(() => import('@/components/rich-text/PlateEditor').then(module => ({ default: module.PlateEditor })))

export interface LingnetMarkdownFileHandle { confirmLeave(): boolean }
type FileVersion = { text: string; mtime: number; editable: boolean }
interface Props {
  file: FileVersion
  signal: AbortSignal
  disabled?: boolean
  outlineTarget?: HTMLElement | null
  onSaving: (saving: boolean) => void
  onSave: (text: string, mtime: number) => Promise<void>
}

export const LingnetMarkdownFile = forwardRef<LingnetMarkdownFileHandle, Props>(function LingnetMarkdownFile(
  { file, signal, disabled, outlineTarget, onSaving, onSave }, ref,
) {
  const [editing, setEditing] = useState(false)
  const [ready, setReady] = useState(false)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<HTMLDivElement | null>(null)
  const [editorRoot, setEditorRoot] = useState<HTMLElement | null>(null)
  const draft = useRef('')
  const pending = useRef(false)
  const editor = useRef<PlateEditorHandle>(null)
  const text = () => editor.current?.snapshotMarkdown() ?? draft.current

  function confirmLeave() {
    if (pending.current) return false
    if (editing && text() !== file.text && !window.confirm('有没保存的修改，放弃吗？')) return false
    setEditing(false)
    setError('')
    return true
  }
  useImperativeHandle(ref, () => ({ confirmLeave }))

  useEffect(() => {
    if (!editing) return
    function unload(event: BeforeUnloadEvent) {
      if (pending.current || text() !== file.text) event.preventDefault()
    }
    window.addEventListener('beforeunload', unload)
    return () => window.removeEventListener('beforeunload', unload)
  }, [editing, file.text])

  function start() {
    if (editing || disabled || !file.editable) return
    draft.current = file.text
    setError('')
    setReady(false)
    setEditorRoot(null)
    setEditing(true)
  }

  async function save() {
    if (!ready || !file.editable || pending.current || disabled || signal.aborted) return
    pending.current = true
    setSaving(true)
    onSaving(true)
    setError('')
    try {
      await editor.current?.waitForImages()
      const next = text()
      if (!signal.aborted && next !== file.text) await onSave(next, file.mtime)
      if (!signal.aborted) setEditing(false)
    } catch (reason) {
      if (!signal.aborted) setError(errorMessage(reason))
    } finally {
      pending.current = false
      if (!signal.aborted) {
        setSaving(false)
        onSaving(false)
      }
    }
  }

  return <div className="lingnet-markdown-file">
    {outlineTarget && createPortal(<DocumentOutline root={editing ? editorRoot : preview} />, outlineTarget)}
    {error && <p role="alert">{error}</p>}
    {editing ? <>
      <div className="lingnet-markdown-file-actions">
        <button type="button" disabled={saving} onClick={confirmLeave}>取消</button>
        <button type="button" disabled={saving || !ready} onClick={() => void save()}>保存</button>
      </div>
      <div className="lingnet-markdown-file-editor" inert={saving || disabled}>
        <Suspense fallback={<p role="status">正在加载编辑器…</p>}>
          <Editor ref={editor} modelValue={file.text} markdown autoFocus hideToolbar onReady={root => {
            setEditorRoot(root)
            setReady(true)
          }}
            onModelValueChange={value => { draft.current = value }} onSave={() => void save()}
            onCancel={() => { if (text() === file.text) confirmLeave() }} />
        </Suspense>
      </div>
    </> : <div ref={setPreview} className="lingnet-markdown-file-preview" onDoubleClick={start}>
      {file.editable && <div className="lingnet-markdown-file-actions">
        <button type="button" disabled={disabled} onClick={start}>编辑</button>
      </div>}
      <MarkdownContent text={file.text} />
    </div>}
  </div>
})

function DocumentOutline({ root }: { root: HTMLElement | null }) {
  const [headings, setHeadings] = useState<HTMLElement[]>([])
  useEffect(() => {
    if (!root) { setHeadings([]); return }
    const update = () => setHeadings([...root.querySelectorAll<HTMLElement>('h1,h2,h3,h4,h5,h6')])
    update()
    const observer = new MutationObserver(update)
    observer.observe(root, { subtree: true, childList: true, characterData: true })
    return () => observer.disconnect()
  }, [root])

  return <nav className="lingnet-session-document-outline" aria-label="Markdown 标题目录">
    {headings.map((heading, index) => <button key={index} type="button"
      style={{ paddingLeft: 8 + (Number(heading.tagName[1]) - 1) * 12 }}
      onClick={() => heading.scrollIntoView({ block: 'start', behavior: 'smooth' })}>{heading.textContent}</button>)}
    {!headings.length && <p>当前文档没有标题目录</p>}
  </nav>
}
