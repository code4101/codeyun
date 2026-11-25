import React, { useEffect, useRef, useState } from 'react'
import type { OutboxAttachment } from '@lingnet/api'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetQueuedAttachment } from './LingnetQueuedAttachment'

interface Props {
  api: LingnetHostApi; signal: AbortSignal; terminal: boolean; draft: string; files: OutboxAttachment[]
  change: (text: string) => void; setFiles: (files: OutboxAttachment[]) => void; filesBusy: (busy: boolean) => void
  save: () => void; keydown: (event: KeyboardEvent) => void
}
type Upload = { file: File; id: number; error?: string }

export function LingnetQueuedEditor(props: Props) {
  const { api, signal, terminal, change, setFiles, filesBusy, draft, files, save, keydown } = props
  const [text, setText] = useState(draft)
  const [uploads, setUploads] = useState<Upload[]>([])
  const [notice, setNotice] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const picker = useRef<HTMLInputElement>(null)
  const editor = useRef<HTMLDivElement>(null)
  const picking = useRef(false)
  const pending = useRef<Upload[]>([])
  const nextId = useRef(0)
  const chain = useRef(Promise.resolve())
  const life = useRef<AbortController | undefined>(undefined)
  const latestText = useRef(draft)
  const latestFiles = useRef(files)
  const lastBusy = useRef(false)

  useEffect(() => { latestText.current = draft; setText(draft) }, [draft])
  useEffect(() => { latestFiles.current = files }, [files])
  useEffect(() => {
    const controller = new AbortController()
    life.current = controller
    input.current?.focus()
    const element = picker.current
    const cancel = () => { picking.current = false; input.current?.focus() }
    element?.addEventListener('cancel', cancel)
    return () => {
      controller.abort()
      element?.removeEventListener('cancel', cancel)
      if (lastBusy.current) { lastBusy.current = false; filesBusy(false) }
    }
  }, [filesBusy])

  function updateText(text: string) { latestText.current = text; setText(text); change(text) }
  function updateFiles(files: OutboxAttachment[]) { latestFiles.current = files; setFiles(files) }
  function updateUploads(next: Upload[]) {
    pending.current = next
    setUploads(next)
    const busy = Boolean(next.length)
    if (lastBusy.current !== busy) { lastBusy.current = busy; filesBusy(busy) }
  }

  function enqueue(entry: Upload) {
    const request = life.current?.signal
    if (!request || request.aborted || signal.aborted) return
    updateUploads(pending.current.map(item => item.id === entry.id ? { ...item, error: undefined } : item))
    const active = () => !request.aborted && !signal.aborted && pending.current.some(item => item.id === entry.id)
    chain.current = chain.current.then(async () => {
      if (!active()) return
      try {
        const saved: OutboxAttachment[] = await api.uploadFiles([entry.file])
        if (!active()) return
        if (terminal) {
          let next = Math.max(0, ...latestFiles.current.map(file => Number(file.tag?.match(/\d+/)?.[0]) || 0))
          for (const file of saved) file.tag = `[Image #${++next}]`
          updateText(`${latestText.current} ${saved.map(file => file.tag).join(' ')}`.trim())
        }
        updateFiles([...latestFiles.current, ...saved])
        updateUploads(pending.current.filter(item => item.id !== entry.id))
      } catch (reason) {
        if (active()) updateUploads(pending.current.map(item => item.id === entry.id ? { ...item, error: errorMessage(reason) } : item))
      }
    })
  }

  function add(incoming: File[]) {
    const incomingFiles = incoming.filter(file => file.size > 0)
    if (latestFiles.current.length + pending.current.length + incomingFiles.length > 20) {
      setNotice('最多添加 20 个附件'); return
    }
    setNotice('')
    const added = incomingFiles.map(file => ({ file, id: ++nextId.current }))
    updateUploads([...pending.current, ...added])
    added.forEach(enqueue)
  }

  function removeFile(file: OutboxAttachment) {
    updateFiles(latestFiles.current.filter(item => item.path !== file.path))
    if (file.tag) updateText(latestText.current.split(file.tag).join(''))
  }

  return <div className="queue-editor" ref={editor}
    onBlur={event => {
      if (event.relatedTarget instanceof Node && editor.current?.contains(event.relatedTarget)) return
      if (!event.relatedTarget && !(event.target instanceof HTMLTextAreaElement)) return
      const request = life.current?.signal
      setTimeout(() => {
        if (request && !request.aborted && !signal.aborted && !picking.current && !pending.current.length
          && !editor.current?.contains(document.activeElement)) save()
      }, 0)
    }} onPaste={event => {
      const files = Array.from(event.clipboardData.files)
      if (!files.length) return
      event.preventDefault(); event.stopPropagation(); add(files)
    }} onDragOver={event => { event.preventDefault(); event.stopPropagation() }} onDrop={event => {
      if (!event.dataTransfer.files.length) return
      event.preventDefault(); event.stopPropagation(); add(Array.from(event.dataTransfer.files))
    }}>
    <textarea ref={input} className="queued-edit" aria-label="编辑排队提问" rows={3} value={text}
      onChange={event => updateText(event.currentTarget.value)} onKeyDown={event => {
        event.stopPropagation(); keydown(event.nativeEvent)
      }} />
    <div className="edit-files">
      {files.map(file => <span key={file.path} className="edit-file">
        <LingnetQueuedAttachment item={file} api={api} signal={signal} />
        <button type="button" aria-label={`移除附件 ${file.name}`} onClick={() => removeFile(file)}>×</button>
      </span>)}
      {uploads.map(upload => <span key={upload.id} className="edit-file">
        <button type="button" title={upload.error} disabled={!upload.error} onClick={() => enqueue(upload)}>
          {upload.file.name} · {upload.error ? '上传失败，点击重传' : '上传中…'}</button>
        <button type="button" aria-label={`移除附件 ${upload.file.name}`} onClick={() => {
          updateUploads(pending.current.filter(item => item.id !== upload.id))
        }}>×</button>
      </span>)}
      <input ref={picker} type="file" multiple hidden onChange={event => {
        picking.current = false
        add(Array.from(event.currentTarget.files ?? []))
        event.currentTarget.value = ''
        input.current?.focus()
      }} />
      <button type="button" aria-label="添加图片或文件" onClick={() => { picking.current = true; picker.current?.click() }}>＋</button>
    </div>
    {notice && <p role="alert" className="lingnet-queued-notice">{notice}</p>}
  </div>
}
