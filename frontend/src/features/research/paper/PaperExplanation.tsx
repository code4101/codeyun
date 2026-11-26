import React, { useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { PlateEditor, type PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import Markdown from '@/plugins/modules/lingnet/LingnetMarkdownContent'
import type { FaqEntry, FaqSource } from './paperFaq'
import './paperExplanation.css'

export type ExplanationChange = { question: string; answer: string }
interface Props {
  item: FaqEntry
  editable: boolean
  busy: boolean
  onDetach: () => void
  onSave: (change: ExplanationChange) => void
  onPromote: () => void
  onSource: (source: FaqSource) => void
}

export default function PaperExplanation({ item, editable, busy, onDetach, onSave, onPromote, onSource }: Props) {
  const [editing, setEditing] = useState<string | null>(null)
  return <details className="paper-explanation" onClick={event => event.stopPropagation()} onMouseDown={event => event.stopPropagation()}>
    <summary><span className="kind">解读</span><span className="explanation-title">{item.question}</span></summary>
    <div className="explanation-body">
      {editable && editing === item.version ? <ExplanationForm key={item.version} item={item} busy={busy} onSave={onSave}
        onCancel={() => setEditing(null)} /> : <>
        <Markdown text={item.answer} />
        {item.evidence && <p className="evidence">依据：{item.evidence}</p>}
        <div className="actions">
          {item.source.session && <button type="button" onClick={() => onSource(item.source)}>来源对话</button>}
          {editable && <>
            <button type="button" disabled={busy} onClick={() => setEditing(item.version)}>编辑</button>
            {item.in_faq === false && <button type="button" disabled={busy} onClick={onPromote}>存入 FAQ</button>}
            <button type="button" disabled={busy} onClick={onDetach}>移除关联</button>
          </>}
        </div>
      </>}
    </div>
  </details>
}

function ExplanationForm({ item, busy, onSave, onCancel }: {
  item: FaqEntry; busy: boolean; onSave: (change: ExplanationChange) => void; onCancel: () => void
}) {
  const [question, setQuestion] = useState(item.question)
  const [answer, setAnswer] = useState(item.answer)
  const [preparing, setPreparing] = useState(false)
  const [error, setError] = useState('')
  const editor = useRef<PlateEditorHandle>(null)
  const saving = useRef(false)

  async function save() {
    const current = editor.current
    if (busy || saving.current || !current) return
    saving.current = true
    setPreparing(true)
    setError('')
    try {
      await current.waitForImages()
      if (current !== editor.current) return
      const title = question.trim()
      const body = (current.snapshotMarkdown() ?? answer).trim()
      if (title && body) onSave({ question: title, answer: body })
    } catch (cause) {
      if (current === editor.current) setError(errorMessage(cause))
    } finally {
      saving.current = false
      if (current === editor.current) setPreparing(false)
    }
  }

  const locked = preparing || busy
  return <form onSubmit={event => { event.preventDefault(); void save() }}>
    <label>标题<input value={question} onChange={event => setQuestion(event.target.value)} maxLength={4000} required disabled={locked} /></label>
    <div>讲解<PlateEditor ref={editor} modelValue={answer} onModelValueChange={setAnswer} markdown readOnly={locked}
      onSave={() => void save()} /></div>
    {error && <p role="alert">{error}</p>}
    <div className="actions">
      <button type="submit" disabled={locked || !question.trim() || !answer.trim()}>保存</button>
      <button type="button" disabled={locked} onClick={onCancel}>取消</button>
    </div>
  </form>
}
