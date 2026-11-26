import React, { useState } from 'react'
import { WorkbookDialog } from './WorkbookControls'
import type { WorkbookPrompt } from './WorkbookEditor'

export function WorkbookOperation({ prompt, close, execute, busy, failure }: {
  prompt: WorkbookPrompt
  close: () => void
  execute: (operation: () => Promise<void>) => Promise<boolean>
  busy: boolean
  failure: string
}) {
  const [value, setValue] = useState(prompt.defaultValue ?? '')
  const [validation, setValidation] = useState('')
  return <WorkbookDialog title={prompt.title} close={close} busy={busy} onSubmit={event => {
    event.preventDefault()
    const title = value.trim()
    if (prompt.defaultValue !== undefined && !title) { setValidation('名称不能为空'); return }
    void execute(() => prompt.submit(title)).then(success => { if (success) close() })
  }}>
    {prompt.description && <p>{prompt.description}</p>}
    {prompt.defaultValue !== undefined && <label>名称
      <input autoFocus aria-label="名称" disabled={busy} value={value} onChange={event => {
        setValue(event.currentTarget.value)
        setValidation('')
      }} />
    </label>}
    {(validation || failure) && <p role="alert">{validation || failure}</p>}
    <footer><button type="button" disabled={busy} onClick={close}>取消</button>
      <button type="submit" disabled={busy}>{prompt.submitLabel}</button>
    </footer>
  </WorkbookDialog>
}
