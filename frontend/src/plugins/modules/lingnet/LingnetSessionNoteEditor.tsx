import React, { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import { errorMessage } from '@/api/httpErrors'
import './lingnetSessionNotes.css'

const Editor = lazy(() => import('@/components/rich-text/PlateEditor').then(module => ({ default: module.PlateEditor })))

export function LingnetSessionNoteEditor({ label, text, signal, memo, active = true, save, remove, close, onBusy }: {
  label: string
  text: string
  signal: AbortSignal
  memo?: boolean
  active?: boolean
  save: (text: string) => Promise<void>
  remove?: () => Promise<void>
  close: () => void
  onBusy?: (busy: boolean) => void
}) {
  const editor = useRef<PlateEditorHandle>(null)
  const live = useRef(true)
  const pending = useRef(false)
  const [ready, setReady] = useState(false)
  const [busy, setBusy] = useState(false)
  const [confirming, confirm] = useState(false)
  const [hasText, setHasText] = useState(!!text.trim())
  const [error, setError] = useState('')
  useEffect(() => {
    live.current = true
    return () => { live.current = false }
  }, [])

  async function run(action: () => Promise<void>) {
    if (pending.current || signal.aborted) return
    pending.current = true
    setBusy(true)
    onBusy?.(true)
    setError('')
    try {
      await action()
      if (live.current && !signal.aborted) close()
    } catch (reason) {
      if (live.current && !signal.aborted) setError(errorMessage(reason))
    } finally {
      pending.current = false
      if (live.current && !signal.aborted) {
        setBusy(false)
        onBusy?.(false)
      }
    }
  }

  function submit() {
    if (!ready || confirming || (memo && !hasText)) return
    void run(async () => {
      await editor.current?.waitForImages()
      if (signal.aborted || !live.current) return
      const markdown = editor.current?.snapshotMarkdown()
      if (markdown === undefined) throw new Error('正文编辑器尚未就绪')
      const body = memo ? markdown.trim() : markdown
      if (memo && (!body || Array.from(body).length > 20000)) {
        throw new Error(body ? '备忘内容不能超过 20000 字符' : '请输入备忘内容')
      }
      await save(body)
    })
  }

  function cancel() {
    if (pending.current) return
    if (!confirming) { close(); return }
    confirm(false)
    setError('')
    requestAnimationFrame(() => editor.current?.focus())
  }

  return <form className="lingnet-note-editor" aria-label={label} onSubmit={event => {
    event.preventDefault()
    submit()
  }} onKeyDown={event => {
    if (event.key !== 'Escape' || event.nativeEvent.isComposing) return
    event.preventDefault()
    event.stopPropagation()
    cancel()
  }}>
    {confirming && <p>删除这张备忘卡片？</p>}
    <div hidden={confirming} inert={busy} className={memo ? 'lingnet-memo-editor-body' : 'lingnet-excerpt-editor-body'}>
      <Suspense fallback={<p role="status">正在加载编辑器…</p>}>
        <Editor ref={editor} modelValue={text} markdown autoFocus={active} hideToolbar={memo} saveOnEnter={memo}
          onReady={() => {
            setReady(true)
            if (active) editor.current?.focus()
          }} onModelValueChange={value => setHasText(!!value.trim())}
          onSave={submit} onCancel={cancel} />
      </Suspense>
    </div>
    {error && <p role="alert">{error}</p>}
    <div className="lingnet-note-actions">
      {confirming && remove ? <>
        <button type="button" disabled={busy} onClick={cancel}>返回</button>
        <button type="button" className="lingnet-note-danger" disabled={busy} onClick={() => void run(remove)}>确认删除</button>
      </> : <>
        {remove && <button type="button" className="lingnet-note-danger" disabled={busy}
          onClick={() => { confirm(true); setError('') }}>删除</button>}
        <button type="button" disabled={busy} onClick={close}>取消</button>
        <button type="submit" className="lingnet-note-primary" disabled={busy || !ready || (memo && !hasText)}>保存</button>
      </>}
    </div>
  </form>
}
