import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { CalendarWorkspace } from './CalendarWorkspace'
import type { CalendarWorkspaceModel } from './calendarWorkspaceModel'
import type { CalendarContext, CalendarPresentation, CalendarPrompt, CalendarSource } from './calendarControllerTypes'
import type { createCalendarController } from './calendarController'

export type CalendarViewProps = CalendarPresentation & {
  context: CalendarContext
  source: CalendarSource
  label?: string
}

export function CalendarView({ context, source, label = '日历视图', ...presentation }: CalendarViewProps) {
  const mounted = useRef<ReturnType<typeof createCalendarController> | null>(null)
  const latest = useRef(presentation)
  const settle = useRef<((confirmed: boolean) => void) | null>(null)
  const [request, setRequest] = useState<CalendarPrompt>()
  const [error, setError] = useState('')
  const [model, setModel] = useState<CalendarWorkspaceModel>()
  useLayoutEffect(() => {
    latest.current = presentation
    mounted.current?.update(presentation)
  }, [presentation.active, presentation.filterTarget, presentation.settings])
  useEffect(() => {
    const { signal } = context
    if (signal.aborted) return
    const lifetime = new AbortController()
    const dispose = () => {
      lifetime.abort()
      settle.current?.(false)
      settle.current = null
      mounted.current?.dispose()
      mounted.current = null
    }
    signal.addEventListener('abort', dispose, { once: true })
    setError('')
    setModel(undefined)
    setRequest(undefined)
    void import('./calendarController').then(({ createCalendarController }) => {
      if (lifetime.signal.aborted) return
      mounted.current = createCalendarController({
        context: { ...context, signal: lifetime.signal }, source, initial: latest.current, publish: setModel,
        prompt: value => new Promise(resolve => {
          settle.current?.(false)
          settle.current = resolve
          setRequest(value)
        }),
      })
    }).catch(reason => {
      if (!lifetime.signal.aborted) setError(errorMessage(reason))
    })
    return () => { signal.removeEventListener('abort', dispose); dispose() }
  }, [context, source])

  if (error) return <div className="detail-module-state" role="alert">{label}加载失败：{error}{' '}
    <button type="button" onClick={() => window.location.reload()}>重新加载</button>
  </div>
  if (!model) return <div className="detail-module-state" role="status">正在加载{label}…</div>
  return <>
    <CalendarWorkspace model={model} />
    {request && !context.signal.aborted && <CalendarPromptDialog request={request} done={confirmed => {
      settle.current?.(confirmed)
      settle.current = null
      setRequest(undefined)
    }} />}
  </>
}

function CalendarPromptDialog({ request, done }: { request: CalendarPrompt; done: (confirmed: boolean) => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])
  return <dialog ref={dialog} aria-label={request.title} className="calendar-prompt"
    onCancel={event => { event.preventDefault(); done(false) }}>
    <h2>{request.title}</h2>
    <p>{request.message}</p>
    <footer>
      {request.cancelText && <button type="button" onClick={() => done(false)}>{request.cancelText}</button>}
      <button type="button" className="calendar-prompt-confirm" onClick={() => done(true)}>{request.confirmText}</button>
    </footer>
  </dialog>
}
