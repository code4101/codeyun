import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import DOMPurify from 'dompurify'
import { copyTextToClipboard } from '@/utils/codeyunLinks'
import './sourceHtmlNoteEditor.css'

export type SourceEditKind = 'source-input' | 'source-image'
type ImageTarget = { image: HTMLImageElement; x: number; y: number }

const sanitize = (value: string) => DOMPurify.sanitize(value, {
  FORBID_TAGS: ['script', 'iframe', 'object', 'embed', 'link', 'meta', 'title', 'style'],
})

function safeUrl(value: string, image: boolean): string | undefined {
  if (!value.trim()) return
  try {
    const url = new URL(value, window.location.href)
    if (url.protocol === 'http:' || url.protocol === 'https:') return url.href
    if (!image && (url.protocol === 'mailto:' || url.protocol === 'tel:')) return url.href
    if (image && (url.protocol === 'blob:' || /^data:image\//i.test(url.href))) return url.href
  } catch { /* An invalid URL has no open or copy action. */ }
}

/** Source imports keep their tables and inline formatting instead of going through the HTML editor's schema. */
export function SourceHtmlNoteEditor({ value, layout, readOnly, beginEdit, endEdit, onChange, onCopyResult }: {
  value: string
  layout: 'fill' | 'flow'
  readOnly: boolean
  beginEdit: () => void
  endEdit: () => void
  onChange: (value: string, kind: SourceEditKind) => void
  onCopyResult: (success: boolean) => void
}) {
  const host = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const latest = useRef(value)
  const [target, setTarget] = useState<ImageTarget | null>(null)

  useLayoutEffect(() => {
    const element = host.current
    if (!element) return
    // Echoes of an edit must leave the browser's selection and undo stack intact.
    if (element.innerHTML === value) { latest.current = value; return }
    const html = sanitize(value)
    if (element.innerHTML !== html) {
      setTarget(null)
      element.innerHTML = html
    }
    latest.current = html
  }, [value])

  useLayoutEffect(() => { if (readOnly) setTarget(null) }, [readOnly])
  useLayoutEffect(() => {
    if (!target || !menu.current) return
    const bounds = menu.current.getBoundingClientRect()
    menu.current.style.left = `${Math.max(8, Math.min(target.x + 8, window.innerWidth - bounds.width - 8))}px`
    menu.current.style.top = `${Math.max(8, Math.min(target.y + 8, window.innerHeight - bounds.height - 8))}px`
  }, [target])

  useEffect(() => {
    if (!target) return
    function outside(event: PointerEvent) {
      if (event.target instanceof Node && !menu.current?.contains(event.target)) setTarget(null)
    }
    function dismiss(event: KeyboardEvent) { if (event.key === 'Escape') setTarget(null) }
    function resize() { setTarget(null) }
    window.addEventListener('pointerdown', outside)
    window.addEventListener('keydown', dismiss)
    window.addEventListener('resize', resize)
    return () => {
      window.removeEventListener('pointerdown', outside)
      window.removeEventListener('keydown', dismiss)
      window.removeEventListener('resize', resize)
    }
  }, [target])

  function publish(kind: SourceEditKind) {
    const element = host.current
    if (readOnly || !element) return
    const raw = element.innerHTML
    const html = sanitize(raw)
    if (html !== raw) element.innerHTML = html
    if (html === latest.current) return
    latest.current = html
    onChange(html, kind)
  }

  function modifyImage(edit: (image: HTMLImageElement) => void) {
    if (readOnly || !target || !host.current?.contains(target.image)) return
    edit(target.image)
    publish('source-image')
  }

  const imageUrl = target && safeUrl(target.image.getAttribute('src') ?? target.image.currentSrc, true)
  return <>
    <div ref={host} className={`source-html-preview is-${layout}`} role="textbox" aria-label="导入正文" aria-multiline="true"
      contentEditable={!readOnly} aria-readonly={readOnly} tabIndex={readOnly ? 0 : undefined} suppressContentEditableWarning
      onFocus={beginEdit} onBlur={() => { setTarget(null); publish('source-input'); endEdit() }}
      onInput={() => { setTarget(null); publish('source-input') }} onClick={event => {
        const element = event.target instanceof Element ? event.target : null
        const image = element?.closest<HTMLImageElement>('img[src]')
        if (image && host.current?.contains(image)) {
          event.preventDefault()
          event.stopPropagation()
          setTarget({ image, x: event.clientX, y: event.clientY })
          return
        }
        setTarget(null)
        const link = element?.closest<HTMLAnchorElement>('a[href]')
        if (!link || !host.current?.contains(link)) return
        event.preventDefault()
        event.stopPropagation()
        const href = safeUrl(link.getAttribute('href') ?? '', false)
        if (href) window.open(href, '_blank', 'noopener,noreferrer')
      }} />
    {target && createPortal(<div ref={menu} className="source-image-menu" role="group" aria-label="导入图片操作"
      onMouseDown={event => event.preventDefault()} onClick={event => event.stopPropagation()}>
      {!readOnly && ['30%', '50%', '100%'].map(width => <button type="button" key={width} onClick={() => modifyImage(image => {
        image.style.width = width
        image.style.maxWidth = '100%'
        image.style.height = 'auto'
      })}>{width}</button>)}
      {imageUrl && <>
        <a href={imageUrl} target="_blank" rel="noopener noreferrer" onClick={() => setTarget(null)}>原图</a>
        <button type="button" onClick={() => { void copyTextToClipboard(imageUrl).then(() => onCopyResult(true), () => onCopyResult(false)) }}>复制链接</button>
      </>}
      {!readOnly && <button type="button" className="source-image-delete" onClick={() => {
        modifyImage(image => image.remove()); setTarget(null)
      }}>删除</button>}
    </div>, document.body)}
  </>
}
