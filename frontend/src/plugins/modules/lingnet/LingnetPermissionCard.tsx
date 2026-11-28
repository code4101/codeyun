import React, { lazy, Suspense, useId, useState } from 'react'
import type { PermissionAnswer, PermissionRequest } from '@lingnet/apiClient'
import { toolDetail, toolVerb } from '@lingnet/chat/toolSummary'
import './lingnetPermissionCard.css'

const LingnetMarkdownContent = lazy(() => import('@/components/rich-text/LingnetMarkdownContent'))

interface Question {
  id?: string
  question: string
  header?: string
  isSecret?: boolean
  multiSelect?: boolean
  options?: { label: string; description?: string }[]
}

const questionKey = (question: Question) => question.id ?? question.question

function QuestionInput({ question, value, onChange }: {
  question: Question; value: string; onChange(value: string): void
}) {
  const [revealed, setRevealed] = useState(false)
  return <div className="approval-input">
    <input aria-label={question.question} placeholder="其他（自行输入）"
      type={question.isSecret && !revealed ? 'password' : 'text'} value={value}
      onChange={event => onChange(event.currentTarget.value)} />
    {question.isSecret && value && <button type="button" className="approval-reveal"
      aria-label={revealed ? '隐藏密码' : '显示密码'} onMouseDown={event => event.preventDefault()}
      onClick={() => setRevealed(!revealed)}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6Z" />
        <circle cx="12" cy="12" r="2.5" />
        {!revealed && <path d="m4 4 16 16" />}
      </svg>
    </button>}
  </div>
}

export default function LingnetPermissionCard({ request, busy, harnessLabel, onAnswer }: {
  request: PermissionRequest; busy: boolean; harnessLabel?: string; onAnswer(answer: PermissionAnswer): void
}) {
  const contentId = useId()
  const [expanded, setExpanded] = useState(false)
  const [picks, setPicks] = useState(new Map<string, string[]>())
  const [others, setOthers] = useState(new Map<string, string>())
  const [reason, setReason] = useState('')
  const questions = request.tool_name === 'AskUserQuestion' && Array.isArray(request.input.questions)
    ? request.input.questions as Question[] : []
  const plan = request.tool_name === 'ExitPlanMode' ? String(request.input.plan ?? '') : ''
  const title = request.title || `${harnessLabel || 'AI'} 请求${toolVerb(request.tool_name)}`
  const answerFor = (key: string) => others.get(key)?.trim() || picks.get(key)?.join(', ') || ''
  const deny = () => onAnswer({ allow: false, message: reason.trim() || '用户拒绝了该操作' })

  function toggle(question: Question, label: string) {
    const key = questionKey(question)
    setPicks(previous => {
      const current = previous.get(key) ?? []
      const next = !question.multiSelect ? [label]
        : current.includes(label) ? current.filter(item => item !== label) : [...current, label]
      return new Map(previous).set(key, next)
    })
  }

  function submitAnswers() {
    const answers = Object.fromEntries(questions.map(question => {
      const key = questionKey(question)
      return [key, answerFor(key)]
    }))
    onAnswer({ allow: true, updated_input: { ...request.input, answers } })
  }

  return <div className="permission lingnet-permission-card">
    {questions.length > 0 ? <>
      {questions.map(question => {
        const key = questionKey(question)
        return <div className="question" key={key}>
          <div className="question-title">
            {question.header && <span className="question-tag">{question.header}</span>}
            {question.question}
          </div>
          <div className="options">
            {question.options?.map(option => {
              const selected = picks.get(key)?.includes(option.label) ?? false
              return <button type="button" key={option.label} className={selected ? 'option picked' : 'option'}
                aria-pressed={selected} onClick={() => toggle(question, option.label)}>
                <strong>{option.label}</strong>
                {option.description && <small>{option.description}</small>}
              </button>
            })}
          </div>
          <QuestionInput question={question} value={others.get(key) ?? ''}
            onChange={value => setOthers(previous => new Map(previous).set(key, value))} />
        </div>
      })}
      <div className="actions">
        <button type="button" disabled={busy} onClick={deny}>跳过</button>
        <button type="button" className="primary" disabled={busy || !questions.every(question => answerFor(questionKey(question)))}
          onClick={submitAnswers}>提交回答</button>
      </div>
    </> : <>
      <div className="title">
        <strong>{title}</strong>
        {request.description && <span className="muted">{request.description}</span>}
        {request.decision_reason && <span className="muted">{request.decision_reason}</span>}
      </div>
      <div className={expanded ? 'content-row expanded' : 'content-row'}>
        <button type="button" className="expand" aria-expanded={expanded} aria-controls={contentId}
          aria-label={expanded ? '收起内容' : '展开内容'} onClick={() => setExpanded(!expanded)}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m6 4 4 4-4 4" /></svg>
        </button>
        <div id={contentId} className="content">
          {plan ? <div className="plan"><Suspense fallback={<pre>{plan}</pre>}>
            <LingnetMarkdownContent text={plan} />
          </Suspense></div>
            : <pre>{toolDetail(request.tool_name, request.input).trim()}</pre>}
        </div>
      </div>
      <div className="actions">
        <button type="button" className="primary" disabled={busy} onClick={() => onAnswer({ allow: true })}>允许</button>
        <button type="button" disabled={busy} onClick={deny}>拒绝</button>
        <div className="approval-input reason">
          <input value={reason} onChange={event => setReason(event.currentTarget.value)}
            placeholder="拒绝理由（可选）" aria-label="拒绝理由（可选）" />
        </div>
      </div>
    </>}
  </div>
}
