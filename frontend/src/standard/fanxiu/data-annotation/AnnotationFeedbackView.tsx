import React, { useId, useState } from 'react'
import { createPortal } from 'react-dom'
import { AnnotationDialog } from './AnnotationDialog'
import type { AnnotationFeedbackSnapshot } from './annotationFeedback'
import './shapeSampling.css'
import './annotationFeedback.css'

function StatusIcon({ kind }: { kind: 'error' | 'info' | 'success' | 'warning' }) {
  return <span className={`annotation-feedback-icon is-${kind}`} aria-hidden="true">
    {({ error: '×', info: 'i', success: '✓', warning: '!' })[kind]}
  </span>
}

function FeedbackDialog({ pending }: { pending: NonNullable<AnnotationFeedbackSnapshot['dialog']> }) {
  const { request, accept, dismiss } = pending
  const descriptionId = useId()
  const errorId = useId()
  const [value, setValue] = useState(request.kind === 'prompt' ? request.initialValue : '')
  const [error, setError] = useState('')
  const help = request.kind === 'help'
  const prompt = request.kind === 'prompt'

  function submit() {
    const invalid = prompt ? request.validate?.(value) : ''
    if (invalid) {
      setError(invalid)
      return
    }
    accept(value)
  }

  return <AnnotationDialog name={`feedback-${request.kind}`} title={request.title} descriptionId={descriptionId}
    close={() => dismiss('close')} width={help ? 'min(620px, calc(100vw - 32px))' : undefined} centered>
    <form className="annotation-feedback-form" onSubmit={event => { event.preventDefault(); submit() }}>
      {help ? <div id={descriptionId} className="data-annotation-help">
        {request.sections.map(section => <section key={section.title} className="data-annotation-help-section">
          <h4>{section.title}</h4>
          {section.lines.map(line => <p key={line}>{line}</p>)}
        </section>)}
      </div> : <p id={descriptionId} className="annotation-feedback-question">
        {request.warning && <StatusIcon kind="warning" />}
        {request.message}
      </p>}
      {prompt && <div className="annotation-feedback-field">
        <input type="text" aria-labelledby={descriptionId} aria-invalid={Boolean(error)}
          aria-describedby={error ? errorId : undefined} data-dialog-default value={value}
          onFocus={event => event.currentTarget.select()}
          onChange={event => { setValue(event.currentTarget.value); setError('') }} />
        {error && <div id={errorId} role="alert" className="annotation-feedback-error">{error}</div>}
      </div>}
      <div className="annotation-feedback-actions">
        {!help && <button type="button" onClick={() => dismiss('cancel')}>{request.cancelText ?? 'Cancel'}</button>}
        <button type="submit" data-dialog-default={prompt ? undefined : true}
          className={request.kind === 'confirm' && request.danger ? 'is-danger' : 'is-primary'}>
          {request.confirmText ?? 'OK'}
        </button>
      </div>
    </form>
  </AnnotationDialog>
}

export default function AnnotationFeedbackView({ snapshot }: { snapshot: AnnotationFeedbackSnapshot }) {
  type Notice = AnnotationFeedbackSnapshot['notices'][number]
  const groups = new Map<HTMLElement, Notice[]>()
  for (const item of snapshot.notices) {
    const target = item.target ?? document.body
    if (!target.isConnected) continue
    const group = groups.get(target)
    if (group) group.push(item)
    else groups.set(target, [item])
  }

  return <>
    {snapshot.dialog && <FeedbackDialog key={snapshot.dialog.id} pending={snapshot.dialog} />}
    {[...groups].map(([target, notices]) => createPortal(<div className="annotation-feedback-notices">
      {notices.map(notice => <div key={notice.id} role={notice.kind === 'error' ? 'alert' : 'status'}
        className={`annotation-feedback-notice is-${notice.kind}`}>
        <StatusIcon kind={notice.kind} />
        <span>{notice.text}</span>
      </div>)}
    </div>, target, target.dataset.annotationDialog ?? 'workspace'))}
  </>
}
