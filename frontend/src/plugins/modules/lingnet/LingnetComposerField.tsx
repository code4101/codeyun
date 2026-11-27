import React, { useCallback } from 'react'
import type { ComposerFieldBindings } from '@lingnet/chat/composerFieldBindings'
import './lingnetComposerField.css'

interface ComposerFieldProps {
  bindings: ComposerFieldBindings
  readonly: boolean
  disabled: boolean
  placeholder?: string
}

export default function LingnetComposerField({ bindings, readonly, disabled, placeholder }: ComposerFieldProps) {
  const attachField = useCallback((field: HTMLTextAreaElement | null) => {
    if (!field) return
    const detach = bindings.attach(field)
    const events = new AbortController()
    const options = { signal: events.signal }
    // The composer controller works with native InputEvent, IME and clipboard events.
    field.addEventListener('input', bindings.input, options)
    field.addEventListener('keydown', bindings.keydown, options)
    field.addEventListener('paste', bindings.paste, options)
    field.addEventListener('focus', bindings.focusChanged, options)
    field.addEventListener('blur', bindings.focusChanged, options)
    field.addEventListener('compositionstart', bindings.compositionStart, options)
    field.addEventListener('compositionend', bindings.compositionEnd, options)
    return () => {
      events.abort()
      detach()
    }
  }, [bindings])

  const attachGrip = useCallback((grip: HTMLButtonElement | null) => {
    if (!grip) return
    const events = new AbortController()
    const options = { signal: events.signal }
    grip.addEventListener('pointerdown', bindings.resizeStart, options)
    grip.addEventListener('pointermove', bindings.resizeMove, options)
    grip.addEventListener('pointerup', bindings.resizeStop, options)
    grip.addEventListener('pointercancel', bindings.resizeStop, options)
    grip.addEventListener('lostpointercapture', bindings.resizeStop, options)
    grip.addEventListener('keydown', bindings.resizeKeydown, options)
    return () => {
      events.abort()
      bindings.resizeStop()
    }
  }, [bindings])

  return <>
    {!readonly && <button ref={attachGrip} type="button" className="composer-resize" role="separator"
      aria-orientation="horizontal" aria-label="调整输入框高度" onClick={event => event.preventDefault()} />}
    <textarea ref={attachField} className="composer-input" rows={1} aria-label="消息"
      disabled={disabled} readOnly={readonly} placeholder={placeholder} />
  </>
}
