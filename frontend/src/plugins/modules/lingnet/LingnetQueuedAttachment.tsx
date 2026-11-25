import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { OutboxAttachment } from '@lingnet/api'
import { localImageUrl } from '@lingnet/chat/localFiles'
import type { LingnetHostApi } from './lingnetHostApi'

export function LingnetQueuedAttachment({ item, label = item.name, inline, api, signal }: {
  item: OutboxAttachment; label?: string; inline?: boolean; api: LingnetHostApi; signal: AbortSignal
}) {
  const [open, setOpen] = useState(false)
  const [url, setUrl] = useState('')
  const [unavailable, setUnavailable] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const id = useId()
  const image = inline || item.kind === 'image' || /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(item.name)

  useEffect(() => {
    if (!open || url || signal.aborted) return
    let live = true
    setUnavailable(false)
    void localImageUrl(api, item.path).then(result => {
      if (live && !signal.aborted) setUrl(result)
    }).catch(() => { if (live && !signal.aborted) setUnavailable(true) })
    return () => { live = false }
  }, [api, item.path, open, signal, url])

  useLayoutEffect(() => {
    if (!open || !anchor.current || !popup.current) return
    const button = anchor.current, box = popup.current
    const place = () => {
      const bounds = button.getBoundingClientRect()
      box.style.left = `${Math.max(4, Math.min(bounds.left, innerWidth - box.offsetWidth - 4))}px`
      const top = bounds.top >= box.offsetHeight + 8 ? bounds.top - box.offsetHeight - 4 : bounds.bottom + 4
      box.style.top = `${Math.max(4, Math.min(top, innerHeight - box.offsetHeight - 4))}px`
    }
    const observer = new ResizeObserver(place)
    observer.observe(box)
    place()
    const close = () => setOpen(false)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', close)
    return () => {
      observer.disconnect()
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [open])

  if (!image) return <span className="lingnet-queued-file" title={item.name}>{label}</span>
  return <>
    <button ref={anchor} type="button" className={`lingnet-queued-file${inline ? ' image-tag' : ''}`} aria-label={`预览 ${label}`}
      aria-describedby={open ? id : undefined}
      onPointerEnter={event => { if (event.pointerType === 'mouse') setOpen(true) }}
      onPointerLeave={event => { if (event.pointerType === 'mouse') setOpen(false) }}
      onClick={event => {
        event.stopPropagation()
        const mouse = (event.nativeEvent as PointerEvent).pointerType === 'mouse'
        setOpen(value => mouse || !value)
      }}
      onDoubleClick={event => event.stopPropagation()} onBlur={() => setOpen(false)} onKeyDown={event => {
        if (event.key === 'Escape' && open) { event.preventDefault(); event.stopPropagation(); setOpen(false) }
      }}>{label}</button>
    {open && createPortal(<div ref={popup} className="lingnet-queued-preview" id={id} role="tooltip">
      {url ? <img src={url} alt={item.name} /> : <span>{unavailable ? '无法加载图片' : '加载中…'}</span>}
    </div>, document.body)}
  </>
}
