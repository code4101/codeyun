import React, { useCallback, useLayoutEffect, useRef } from 'react'
import type { TerminalComposerBindings, TerminalComposerImage } from '@lingnet/chat/terminalComposerBindings'
import '@lingnet/chat/terminalComposerImages.css'
import LingnetDraftImagePreview from './LingnetDraftImagePreview'
import './lingnetTerminalComposer.css'

export default function LingnetTerminalComposer({ bindings, images, placeholder, signal }: {
  bindings: TerminalComposerBindings; images: TerminalComposerImage[]; placeholder: string; signal: AbortSignal
}) {
  const measure = useRef<HTMLTextAreaElement>(null)
  const resizeField = useRef<() => void>(undefined)
  useLayoutEffect(() => { resizeField.current?.() }, [placeholder])

  const attachField = useCallback((field: HTMLTextAreaElement | null) => {
    const ruler = measure.current
    if (!field || !ruler || signal.aborted) return
    const textarea = field
    let width = -1
    let composing = false
    const resize = () => {
      const available = textarea.getBoundingClientRect().width
      if (!available) return
      width = available
      const { lineHeight, paddingTop, paddingBottom } = getComputedStyle(textarea)
      const row = parseFloat(lineHeight)
      const padding = parseFloat(paddingTop) + parseFloat(paddingBottom)
      // Measure wrapped hint text without changing the active field or its caret.
      ruler.style.width = `${available}px`
      ruler.value = textarea.value || textarea.placeholder
      textarea.style.height = `${Math.min(Math.ceil(row * 8 + padding), ruler.scrollHeight)}px`
    }
    resizeField.current = resize
    const detach = bindings.attach(field, resize)
    const observer = new ResizeObserver(() => {
      if (textarea.getBoundingClientRect().width !== width) resize()
    })
    observer.observe(field)
    const events = new AbortController()
    const options = { signal: events.signal }
    function commit() {
      if (signal.aborted) return
      if (composing) resize()
      else bindings.input(textarea.value)
    }
    function finishComposition() {
      if (!composing) return
      composing = false
      commit()
    }
    field.addEventListener('input', commit, options)
    field.addEventListener('compositionstart', () => { composing = true }, options)
    field.addEventListener('compositionend', finishComposition, options)
    field.addEventListener('change', finishComposition, options)
    field.addEventListener('keydown', event => {
      if (!composing && !signal.aborted) bindings.keydown(event)
    }, options)
    field.addEventListener('paste', event => {
      if (!signal.aborted) bindings.paste(event)
    }, options)
    return () => {
      events.abort()
      observer.disconnect()
      detach()
      resizeField.current = undefined
    }
  }, [bindings, signal])

  const previews = images.map(image => image.preview)
  return <>
    {!!images.length && <div className="images">
      {images.map(image => <span key={image.tag} className="image-chip" title={image.name}>
        <LingnetDraftImagePreview src={image.preview} alt={image.name} images={previews} active={!signal.aborted} signal={signal} />
        {image.tag}<button type="button" className="remove-image" title="去掉" aria-label="去掉"
          onClick={() => { if (!signal.aborted) bindings.removeImage(image.tag) }}>✕</button>
      </span>)}
    </div>}
    <textarea ref={measure} className="lingnet-terminal-input lingnet-terminal-measure" rows={1} aria-hidden="true" tabIndex={-1} />
    <textarea ref={attachField} className="lingnet-terminal-input" rows={1} aria-label="终端消息" placeholder={placeholder} />
  </>
}
