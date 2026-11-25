import React, { lazy, memo, Suspense, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type MouseEvent } from 'react'
import { isAxiosError } from 'axios'
import api from '@/api'
import type { PlateMarkdownHandle } from '@/components/rich-text/PlateMarkdownEditor'
import { uploadDataImage } from '@/components/rich-text/plateImageUpload'
import { ResumeDateLabel } from './ResumeDateLabel'
import { ResumeOriginalDialog, type ResumeImage } from './ResumeOriginalDialog'
import { isLatexPage, postResumeImage, useResumeImages } from './resumeImages'
import { renderResumeMarkdown } from './resumeMarkdown'
import type { ResumeEntry, ResumeLane } from './resume'

const PlateMarkdownEditor = lazy(() => import('@/components/rich-text/PlateMarkdownEditor').then(module => ({ default: module.PlateMarkdownEditor })))
type DateKey = 'startDate' | 'endDate'
type Draft = Pick<ResumeEntry, DateKey> & { body: string }

interface Props {
  entry: ResumeEntry
  lane: ResumeLane['key']
  entryId: string
  reverse: boolean
  className: string
  style: CSSProperties
  onSaved: (lane: ResumeLane['key'], entry: ResumeEntry, previous: ResumeEntry) => void
}

export const ResumeCard = memo(function ResumeCard({ entry, lane, entryId, reverse, className, style, onSaved }: Props) {
  const card = useRef<HTMLElement>(null)
  const reading = useRef<HTMLDivElement>(null)
  const editor = useRef<PlateMarkdownHandle>(null)
  const editorRoot = useRef<HTMLElement | null>(null)
  const editorSize = useRef<ResizeObserver | null>(null)
  const request = useRef<AbortController | null>(null)
  const imageUploads = useRef(new Set<AbortController>())
  const focusOnClose = useRef(false)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [editorHeight, setEditorHeight] = useState(0)
  const [editorReady, setEditorReady] = useState(false)
  const [original, setOriginal] = useState<ResumeImage | null>(null)
  const [inView, setInView] = useState(false)
  const bodyMarkdown = useMemo(() => entry.paragraphs.join('\n\n'), [entry.paragraphs])
  const bodyHtml = useMemo(() => renderResumeMarkdown(entry, bodyMarkdown), [entry, bodyMarkdown])
  const hasLatex = bodyHtml.includes('/api/admin/author-resume/latex/')
  const images = useResumeImages(bodyHtml, inView || !!draft)
  const readingHtml = useMemo(() => images.display(bodyHtml), [images, bodyHtml])
  const singleDate = entry.startDate === entry.endDate
  const dateKeys: DateKey[] = singleDate ? ['startDate'] : reverse ? ['endDate', 'startDate'] : ['startDate', 'endDate']

  useLayoutEffect(() => {
    const uploads = imageUploads.current
    return () => {
      editorSize.current?.disconnect()
      request.current?.abort()
      uploads.forEach(upload => upload.abort())
    }
  }, [])

  useLayoutEffect(() => {
    if (!hasLatex || inView || !card.current) return
    if (typeof IntersectionObserver === 'undefined') { setInView(true); return }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(item => item.isIntersecting)) { setInView(true); observer.disconnect() }
    }, { rootMargin: '220px' })
    observer.observe(card.current)
    return () => observer.disconnect()
  }, [hasLatex, inView])

  useLayoutEffect(() => {
    if (!draft && focusOnClose.current) {
      focusOnClose.current = false
      card.current?.focus({ preventScroll: true })
    }
  }, [draft])

  useLayoutEffect(() => {
    if (editorReady && draft) editorRoot.current?.focus({ preventScroll: true })
  }, [editorReady, !!draft])

  function openImage(event: MouseEvent<HTMLDivElement>) {
    const button = (event.target as Element).closest<HTMLButtonElement>('.latex-zoom')
    const path = button?.dataset.latexPage
    if (!button || !path || !isLatexPage(path)) return
    const image = button.querySelector('img')
    setOriginal({ path, preview: image?.getAttribute('src') ?? '', description: image?.alt ?? '' })
  }

  async function uploadImage(dataUrl: string) {
    const controller = new AbortController()
    const uploads = imageUploads.current
    uploads.add(controller)
    setUploading(true)
    try {
      return await uploadDataImage(dataUrl, async form => ({
        errno: 0, data: { url: await postResumeImage(form, controller.signal) },
      }))
    } finally {
      uploads.delete(controller)
      if (!controller.signal.aborted) setUploading(uploads.size > 0)
    }
  }

  function edit() {
    if (draft || request.current) return
    setEditorHeight(reading.current?.getBoundingClientRect().height ?? 0)
    setEditorReady(false)
    setDraft({ startDate: entry.startDate, endDate: entry.endDate, body: bodyMarkdown })
    setError('')
  }

  function closeEditor() {
    if (!draft) return
    imageUploads.current.forEach(upload => upload.abort())
    imageUploads.current.clear()
    editorSize.current?.disconnect()
    editorRoot.current = null
    setUploading(false)
    focusOnClose.current = true
    setDraft(null)
  }

  function cancel() {
    if (!request.current) closeEditor()
  }

  async function persist({ startDate, endDate, body }: Draft) {
    if (request.current) return
    const controller = new AbortController()
    request.current = controller
    setError('')
    setSaving(true)
    try {
      const { data } = await api.patch<ResumeEntry>(`/admin/author-resume/entries/${lane}/${encodeURIComponent(entry.id)}`,
        { startDate, endDate, body }, { signal: controller.signal })
      if (controller.signal.aborted) return
      onSaved(lane, { ...data, endDate: data.endDate ?? data.startDate }, entry)
      closeEditor()
    } catch (failure) {
      if (controller.signal.aborted) return
      const detail = isAxiosError(failure) ? failure.response?.data?.detail : null
      setError(typeof detail === 'string' ? detail : Array.isArray(detail) ? '日期可填年、年/月或年/月/日，正文最多 20000 字。' : '保存失败，请重试。')
    } finally {
      if (!controller.signal.aborted) {
        request.current = null
        setSaving(false)
      }
    }
  }

  function commitDate(key: DateKey, value: string) {
    if (request.current) return
    if (!value) { setError('请输入日期，例如 2011/9 或 2011/9/3。'); return }
    const dates = { startDate: draft?.startDate ?? entry.startDate, endDate: draft?.endDate ?? entry.endDate, [key]: value }
    if (singleDate) dates.endDate = value
    if (draft) { setDraft({ ...draft, ...dates }); setError('') }
    else void persist({ ...dates, body: bodyMarkdown })
  }

  function save() {
    if (!draft || request.current || imageUploads.current.size || !editorReady) return
    const startDate = draft.startDate.trim()
    const endDate = draft.endDate.trim()
    let body: string
    try {
      if (!editor.current) throw new Error('正文编辑器尚未就绪')
      body = editor.current.getMarkdown()
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '读取正文失败')
      return
    }
    if (!startDate || !endDate || !body.trim()) { setError('请填写开始时间、结束时间和正文。'); return }
    if (startDate === entry.startDate && endDate === entry.endDate && body === bodyMarkdown) closeEditor()
    else void persist({ startDate, endDate, body })
  }

  function fitEditor(root: HTMLElement) {
    const source = reading.current
    if (!source) return
    const css = getComputedStyle(source)
    // Match the surrounding timeline without changing the shared Plate theme.
    Object.assign(root.style, {
      height: 'auto', minHeight: css.lineHeight, flex: 'none', padding: '0',
      fontFamily: css.fontFamily, fontSize: css.fontSize, lineHeight: css.lineHeight,
      textAlign: css.textAlign, color: css.color, background: 'transparent',
      whiteSpace: 'normal', overflowWrap: 'anywhere',
    })
    const doc = root.ownerDocument
    doc.documentElement.style.background = doc.body.style.background = 'transparent'
    const rules = doc.createElement('style')
    rules.textContent = `
      [data-slate-editor] > [data-slate-node="element"] { margin-block: 0; }
      [data-slate-editor] > [data-slate-node="element"] + [data-slate-node="element"] { margin-block-start: 6px; }
      [data-slate-editor] p { line-height: inherit; text-wrap: balance; }
      [data-slate-editor] [data-slate-string] { white-space: inherit; }
    `
    doc.head.append(rules)
    const measure = () => setEditorHeight(Math.ceil(root.getBoundingClientRect().height))
    measure()
    editorSize.current?.disconnect()
    editorSize.current = new ResizeObserver(measure)
    editorSize.current.observe(root)
    editorRoot.current = root
    setError('')
    setEditorReady(true)
  }

  const date = (key: DateKey) => <ResumeDateLabel value={draft?.[key] ?? entry[key]} disabled={saving}
    label={singleDate ? '日期' : key === 'startDate' ? '开始时间' : '结束时间'} onCommit={value => commitDate(key, value)} />

  return <section className={className} style={style}>
    {date(dateKeys[0]!)}
    <article id={entryId} ref={card} className="entry" tabIndex={draft ? undefined : 0} onKeyDown={event => {
      if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === 'F2')) {
        event.preventDefault(); edit()
      }
    }}>
      {(!editorReady || !draft) && <div ref={reading} className={`entry-text${draft ? ' entry-loading' : ''}`} inert={!!draft}
        onClick={openImage} onDoubleClick={event => { if (!(event.target as Element).closest('button, a')) edit() }}
        dangerouslySetInnerHTML={{ __html: readingHtml }} />}
      {draft && <form className={`entry-form${editorReady ? '' : ' entry-form-loading'}`}
        onSubmit={event => { event.preventDefault(); save() }} onKeyDown={event => {
          if (event.nativeEvent.isComposing) return
          if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); cancel() }
          if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) { event.preventDefault(); save() }
        }}>
        <div className="entry-editor" style={{ height: Math.max(editorHeight, 26) }} inert={saving}>
          <Suspense fallback={null}><PlateMarkdownEditor ref={editor} initialMarkdown={draft.body} imagePreviews={images.previews}
            uploadImage={uploadImage} onReady={fitEditor} onError={setError} onSave={save} onCancel={cancel} /></Suspense>
        </div>
        <div className="entry-actions">
          <button type="submit" disabled={!editorReady || saving || uploading}>{uploading ? '图片上传中…' : saving ? '保存中…' : '保存'}</button>
          <button type="button" disabled={saving} onClick={cancel}>取消</button>
        </div>
      </form>}
      {error && <p className="entry-error" role="alert">{error}</p>}
      {original && <ResumeOriginalDialog image={original} onClose={() => setOriginal(null)} />}
    </article>
    {dateKeys[1] && date(dateKeys[1])}
  </section>
})
