import React, { useCallback, useEffect, useRef, useState } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import { useScrollTail } from '@/components/useScrollTail'
import { NoteDialog } from '@/features/notes/components/NoteDialog'
import Markdown from '@/plugins/modules/lingnet/LingnetMarkdownContent'
import { emptyFaq, knowledgeChanged, PAPER_KNOWLEDGE_CHANGED, type FaqDraft, type FaqEntry, type FaqSource } from './paperFaq'
import './paperKnowledgeScroll.css'
import './paperFaq.css'

interface Props {
  paper: string
  draft?: FaqDraft | null
  onConsumed?: () => void
  onOpenSource: (source: FaqSource) => void
}
type Form = { draft: FaqDraft; previous?: FaqEntry; key: number }

export default function PaperFaq(props: Props) {
  return <FaqPanel key={props.paper} {...props} />
}

function FaqPanel({ paper, draft, onConsumed, onOpenSource }: Props) {
  const [items, setItems] = useState<FaqEntry[]>([])
  const [editable, setEditable] = useState(false)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const [expanded, setExpanded] = useState('')
  const [form, setForm] = useState<Form | null>(null)
  const [confirm, setConfirm] = useState<FaqEntry | null>(null)
  const editor = useRef<PlateEditorHandle>(null)
  const frame = useScrollTail('y')
  const lifetime = useRef<AbortController>(undefined)
  const reading = useRef<AbortController>(undefined)
  const mutation = useRef(false)
  const formKey = useRef(0)
  const endpoint = `/paper-research/papers/${encodeURIComponent(paper)}/faq`

  const load = useCallback(async () => {
    reading.current?.abort()
    const controller = new AbortController()
    reading.current = controller
    setLoading(true)
    setError('')
    try {
      const { data } = await http.get<{ items: FaqEntry[]; editable: boolean }>(endpoint, { signal: controller.signal })
      if (controller.signal.aborted) return
      setItems(data.items)
      setEditable(data.editable)
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorMessage(cause))
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }, [endpoint])

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    void load()
    return () => { reading.current?.abort(); controller.abort() }
  }, [load])

  useEffect(() => {
    function changed(event: Event) {
      if ((event as CustomEvent).detail === paper && !mutation.current && !form && !confirm) void load()
    }
    window.addEventListener(PAPER_KNOWLEDGE_CHANGED, changed)
    return () => window.removeEventListener(PAPER_KNOWLEDGE_CHANGED, changed)
  }, [paper, form, confirm, load])

  const begin = useCallback((value = emptyFaq(), previous?: FaqEntry) => {
    // An answer already attached to the article keeps its identity when promoted to the FAQ.
    previous ??= value.source.message_id ? items.find(item => item.source.message_id === value.source.message_id
      && item.source.ai === value.source.ai && item.source.session === value.source.session) : undefined
    const initial = previous ?? value
    setForm({ draft: { ...initial, source: { ...initial.source }, in_faq: true }, previous, key: ++formKey.current })
    setError('')
  }, [items])

  useEffect(() => {
    if (!draft || !editable || loading || busy || mutation.current) return
    begin(draft)
    onConsumed?.()
  }, [draft, editable, loading, busy, begin, onConsumed])

  function edit(change: Partial<FaqDraft>) {
    setForm(previous => previous && ({ ...previous, draft: { ...previous.draft, ...change } }))
  }

  async function save() {
    const signal = lifetime.current?.signal
    if (!form || mutation.current || !signal || signal.aborted || !editable) return
    const current = editor.current
    mutation.current = true
    setBusy(true)
    setError('')
    try {
      await current?.waitForImages()
      if (signal.aborted || current !== editor.current) return
      const answer = current?.snapshotMarkdown() ?? form.draft.answer
      if (!form.draft.question.trim() || !answer.trim()) return
      const payload = { ...form.draft, answer, base_version: form.previous?.version }
      reading.current?.abort()
      setLoading(false)
      const { data } = form.previous
        ? await http.put<FaqEntry>(`${endpoint}/${encodeURIComponent(form.previous.id)}`, payload, { signal })
        : await http.post<FaqEntry>(endpoint, payload, { signal })
      if (signal.aborted) return
      setItems(current => [data, ...current.filter(item => item.id !== data.id)])
      setExpanded(data.id)
      setForm(null)
      setQuery('')
      knowledgeChanged(paper)
    } catch (cause) {
      if (!signal.aborted) setError(errorMessage(cause))
    } finally {
      mutation.current = false
      if (!signal.aborted) setBusy(false)
    }
  }

  async function remove(item: FaqEntry) {
    const signal = lifetime.current?.signal
    if (mutation.current || !editable || !signal || signal.aborted) return
    mutation.current = true
    setBusy(true)
    setError('')
    try {
      await http.delete(`${endpoint}/${encodeURIComponent(item.id)}`, { params: { base_version: item.version }, signal })
      if (signal.aborted) return
      setItems(current => current.filter(row => row.id !== item.id))
      knowledgeChanged(paper)
      void load()
    } catch (cause) {
      if (!signal.aborted) setError(errorMessage(cause))
    } finally {
      mutation.current = false
      if (!signal.aborted) { setConfirm(null); setBusy(false) }
    }
  }

  const listed = items.filter(item => item.in_faq !== false)
  const term = query.trim().toLocaleLowerCase()
  const shown = listed.filter(item => `${item.question}\n${item.answer}\n${item.evidence}`.toLocaleLowerCase().includes(term))
  return <div className="paper-knowledge-scroll" ref={frame.frame}>
    <div ref={frame.body}><section className="paper-faq" aria-label="论文 FAQ">
      {editable && !form && <header><button type="button" disabled={busy || loading} onClick={() => begin()}>新增问答</button></header>}
      {loading && <p role="status">正在加载…</p>}
      {error && <p className="error" role="alert">{error}{!form && <> <button type="button" onClick={() => void load()}>重试</button></>}</p>}
      {form ? <form onSubmit={event => { event.preventDefault(); void save() }}>
        <label>问题<input value={form.draft.question} required maxLength={4000} disabled={busy}
          onChange={event => edit({ question: event.target.value })} /></label>
        <div>回答<PlateEditor key={form.key} ref={editor} modelValue={form.draft.answer} markdown readOnly={busy}
          onModelValueChange={answer => edit({ answer })} onSave={() => void save()} /></div>
        <label>论文依据<input value={form.draft.evidence} maxLength={4000} disabled={busy}
          placeholder="例如 §3.1、附录 C.2（选填）" onChange={event => edit({ evidence: event.target.value })} /></label>
        <div className="actions"><button type="submit" disabled={busy || !form.draft.question.trim() || !form.draft.answer.trim()}>
          {busy ? '保存中…' : form.previous ? '保存修改' : '保存'}</button>
          <button type="button" disabled={busy} onClick={() => setForm(null)}>取消</button></div>
      </form> : !loading && <>
        {listed.length > 0 && <input value={query} onChange={event => setQuery(event.target.value)} className="search"
          type="search" aria-label="搜索 FAQ" placeholder="搜索问答" />}
        {!listed.length && !error ? <p className="empty">还没有精选问答。{editable && '点击回答下方的「存入 FAQ」，或直接新增。'}</p>
          : !shown.length && !error && <p className="empty">没有匹配的问答。</p>}
        {shown.map(item => <article key={item.id}>
          <h3><button type="button" aria-expanded={expanded === item.id} onClick={() => setExpanded(expanded === item.id ? '' : item.id)}>
            <span aria-hidden="true">{expanded === item.id ? '▾' : '▸'}</span>{item.question}</button></h3>
          {expanded === item.id && <div className="detail"><Markdown text={item.answer} />
            {item.evidence && <p className="evidence">依据：{item.evidence}</p>}
            <div className="actions">
              {item.source.session && item.source.ai && <button type="button" onClick={() => onOpenSource(item.source)}>查看来源对话</button>}
              {editable && <><button type="button" disabled={busy} onClick={() => begin(item, item)}>编辑</button>
                <button type="button" disabled={busy} onClick={() => setConfirm(item)}>删除</button></>}
            </div>
          </div>}
        </article>)}
      </>}
      {confirm && <NoteDialog title="删除 FAQ" busy={busy} onClose={() => setConfirm(null)} actions={<>
        <button type="button" disabled={busy} onClick={() => setConfirm(null)}>取消</button>
        <button type="button" disabled={busy} onClick={() => void remove(confirm)}>删除</button>
      </>}><p>删除“{confirm.question}”？</p></NoteDialog>}
    </section></div>
  </div>
}
