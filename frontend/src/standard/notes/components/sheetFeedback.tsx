import React, { useId, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { WorkbookDialog } from '../sheets-manager/WorkbookControls'
import { WorkbookScroll } from '../sheets-manager/WorkbookDock'
import '../sheets-manager/workbookWorkspace.css'
import './sheetFeedback.css'

type Tone = 'info' | 'success' | 'warning' | 'error'
type Result = { action: 'confirm'; value: string } | { action: 'cancel' | 'dismiss' }
type Request = {
  title: string
  message: string
  confirm: string
  cancel?: string
  tone?: Tone
  focus?: 'confirm' | 'cancel'
  dismissOnBackdrop?: boolean
  input?: {
    value?: string
    multiline?: boolean
    placeholder?: string
    validate?: (value: string) => string | undefined
  }
}
type Pending = { id: number; request: Request; complete: (result: Result) => void }
type Notice = { id: number; tone: Tone; message: string; timer: number }

function SheetPrompt({ request, complete }: { request: Request; complete: (result: Result) => void }) {
  const { input, title, message, confirm, cancel, tone, dismissOnBackdrop = true, focus = 'confirm' } = request
  const [value, setValue] = useState(input?.value ?? '')
  const [error, setError] = useState('')
  const errorId = useId()
  const field = {
    'aria-label': message, 'aria-invalid': !!error, 'aria-describedby': error ? errorId : undefined,
    autoFocus: true, value, placeholder: input?.placeholder,
    onChange: (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      setValue(event.currentTarget.value)
      setError('')
    },
    onKeyDown: (event: React.KeyboardEvent) => event.stopPropagation(),
  }

  return <WorkbookDialog title={title} className="sheet-feedback-dialog" busy={false} dismissOnBackdrop={dismissOnBackdrop}
    close={() => complete({ action: 'dismiss' })} onSubmit={event => {
      event.preventDefault()
      const invalid = input?.validate?.(value)
      if (invalid) { setError(invalid); return }
      complete({ action: 'confirm', value })
    }}>
    <WorkbookScroll className="sheet-feedback-dialog-content">
      <p className={tone ? `sheet-feedback-message tone-${tone}` : 'sheet-feedback-message'}>{message}</p>
      {input && (input.multiline ? <textarea rows={5} {...field} /> : <input {...field} />)}
      {error && <p id={errorId} role="alert" className="sheet-feedback-validation">{error}</p>}
    </WorkbookScroll>
    <footer onKeyDown={event => event.stopPropagation()}>
      {cancel && <button type="button" autoFocus={!input && focus === 'cancel'} onClick={() => complete({ action: 'cancel' })}>{cancel}</button>}
      <button type="submit" autoFocus={!input && focus === 'confirm'} className="sheet-feedback-confirm">{confirm}</button>
    </footer>
  </WorkbookDialog>
}

/** Owns the notices and pending choices for one mounted sheet workspace. */
export function createSheetFeedback() {
  let host: HTMLDivElement | undefined
  let root: Root | undefined
  let disposed = false
  let nextId = 0
  let notices: Notice[] = []
  const prompts: Pending[] = []

  function render() {
    if (disposed) return
    if (!root) {
      if (!notices.length && !prompts.length) return
      host = document.createElement('div')
      document.body.append(host)
      root = createRoot(host)
    }
    const pending = prompts[0]
    root.render(<>
      {pending && <SheetPrompt key={pending.id} request={pending.request} complete={result => {
        if (prompts[0]?.id !== pending.id) return
        prompts.shift()
        render()
        pending.complete(result)
      }} />}
      {!!notices.length && <div className="sheet-feedback-notices">
        {notices.map(({ id, tone, message }) => (
          <div key={id} role={tone === 'error' ? 'alert' : 'status'} className={`sheet-feedback-notice tone-${tone}`}>{message}</div>
        ))}
      </div>}
    </>)
  }

  function notify(tone: Tone, message: string) {
    if (disposed) return
    const id = ++nextId
    const timer = window.setTimeout(() => {
      notices = notices.filter(notice => notice.id !== id)
      render()
    }, 3000)
    notices.push({ id, message, tone, timer })
    render()
  }

  function reset() {
    for (const notice of notices) window.clearTimeout(notice.timer)
    notices = []
    const pending = prompts.splice(0)
    render()
    for (const prompt of pending) prompt.complete({ action: 'dismiss' })
  }

  return {
    info: (message: string) => notify('info', message),
    success: (message: string) => notify('success', message),
    warning: (message: string) => notify('warning', message),
    error: (message: string) => notify('error', message),
    hasPrompt: () => !!prompts.length,
    ask(request: Request): Promise<Result> {
      if (disposed) return Promise.resolve({ action: 'dismiss' })
      return new Promise(complete => {
        prompts.push({ id: ++nextId, request, complete })
        render()
      })
    },
    reset,
    dispose() {
      disposed = true
      reset()
      queueMicrotask(() => { root?.unmount(); host?.remove() })
    },
  }
}
