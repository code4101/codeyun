import React, { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import type { ImageSize } from '@lingnet/chat/questionSize'
import { conversationPopoverTarget, useConversationPopover } from './useConversationPopover'
import './lingnetMessageImagePreview.css'

export default function LingnetMessageImagePreview({ src, index, label, active, open, loaded }: {
  src: string
  index: number
  label?: string
  active: boolean
  open(): void
  loaded(src: string, size: ImageSize): void
}) {
  const [shown, setShown] = useState(false)
  const anchor = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const visible = shown && active && !!src
  useConversationPopover(visible, anchor, popup, 'top', arrow)
  useEffect(() => {
    setShown(false)
    return () => clearTimeout(timer.current)
  }, [active, src])

  function hide() { clearTimeout(timer.current); setShown(false) }
  function leave() {
    clearTimeout(timer.current)
    timer.current = window.setTimeout(hide, 100)
  }
  function track(event: React.SyntheticEvent<HTMLImageElement>) {
    const { naturalWidth: width, naturalHeight: height } = event.currentTarget
    if (width && height) loaded(src, { width, height })
  }
  return <>
    <button type="button" ref={anchor} className={label ? 'image-tag' : 'image-thumb'}
      title={label ? undefined : `[Image #${index + 1}] · 查看原图`}
      onPointerEnter={event => {
        if (!active || !src || event.pointerType === 'touch' || !window.matchMedia('(hover: hover)').matches) return
        clearTimeout(timer.current)
        timer.current = window.setTimeout(() => setShown(true), 150)
      }} onPointerLeave={leave} onContextMenu={hide} onClick={() => { hide(); open() }}>
      {label ?? <img className="thumb" src={src || undefined} alt="" onLoad={track} />}
    </button>
    {visible && createPortal(<div ref={popup} className="lingnet-message-image-peek" role="tooltip"
      onPointerEnter={() => clearTimeout(timer.current)} onPointerLeave={leave}>
      <img className="peek" src={src} alt="" onLoad={track} />
      <span ref={arrow} className="peek-arrow" aria-hidden="true" />
    </div>, conversationPopoverTarget(anchor.current))}
  </>
}
