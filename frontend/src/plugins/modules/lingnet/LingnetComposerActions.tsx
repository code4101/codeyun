import React, { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useConversationPopover } from './useConversationPopover'
import './lingnetComposerControls.css'
import './lingnetComposerActions.css'

const attachmentChoices = [
  { name: 'photos', label: '选择照片', emphasized: true },
  { name: 'camera', label: '拍照' },
  { name: 'files', label: '浏览文件' },
] as const
const queueChoices = [
  { name: 'pause', label: '暂停器' },
  { name: 'model', label: '模型切换' },
  { name: 'automation', label: '自动化' },
] as const

type QueueAction = (typeof queueChoices)[number]['name']

function ActionMenu<Command extends string>({ active, disabled, label, heading, attachment, children, options, onAction }: {
  active: boolean; disabled: boolean; label: string; heading?: string; attachment?: boolean; children: ReactNode
  options: readonly { name: Command; label: string; emphasized?: boolean }[]
  onAction(name: Command): void
}) {
  const id = useId()
  const anchor = useRef<HTMLButtonElement>(null)
  const surface = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const openingFocus = useRef<'first' | 'last' | undefined>(undefined)
  const [open, setOpen] = useState(false)
  const visible = active && !disabled && open
  const items = () => Array.from(surface.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])

  useConversationPopover(visible, anchor, surface, 'top-start', arrow)
  useEffect(() => {
    if (!active || disabled) setOpen(false)
  }, [active, disabled])
  useEffect(() => {
    if (!visible) return
    const frame = requestAnimationFrame(() => {
      if (openingFocus.current) {
        const rows = items()
        rows[openingFocus.current === 'first' ? 0 : rows.length - 1]?.focus()
      }
      openingFocus.current = undefined
    })
    function outside(event: PointerEvent) {
      if (!(event.target instanceof Node)) return
      if (!anchor.current?.contains(event.target) && !surface.current?.contains(event.target)) setOpen(false)
    }
    function escape(event: KeyboardEvent) {
      if (event.key !== 'Escape' || !(event.target instanceof Node)
        || (!surface.current?.contains(event.target) && !anchor.current?.contains(event.target))) return
      event.preventDefault()
      event.stopPropagation()
      setOpen(false)
      anchor.current?.focus()
    }
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => !entry.isIntersecting)) setOpen(false)
    })
    if (anchor.current) observer.observe(anchor.current)
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape, true)
    return () => {
      cancelAnimationFrame(frame)
      observer.disconnect()
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', escape, true)
    }
  }, [visible])

  function openWithFocus(target: 'first' | 'last') {
    if (visible) {
      const rows = items()
      rows[target === 'first' ? 0 : rows.length - 1]?.focus()
    } else {
      openingFocus.current = target
      setOpen(true)
    }
  }

  function moveMenuFocus(event: React.KeyboardEvent<HTMLUListElement>) {
    if (event.key === 'Tab') {
      anchor.current?.focus()
      setOpen(false)
      return
    }
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    const rows = items()
    if (!rows.length) return
    event.preventDefault()
    const current = rows.indexOf(document.activeElement as HTMLButtonElement)
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length
    rows[index]?.focus()
  }

  return <>
    <button ref={anchor} type="button" className={`attach lingnet-composer-attach${attachment ? '' : ' queue-control-trigger'}`}
      disabled={disabled} aria-label={label} title={heading} aria-haspopup="menu" aria-expanded={visible}
      aria-controls={visible ? id : undefined}
      onClick={event => {
        if (visible) setOpen(false)
        else if (event.detail === 0) openWithFocus('first')
        else { openingFocus.current = undefined; setOpen(true) }
      }} onKeyDown={event => {
        if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
        event.preventDefault()
        openWithFocus(event.key === 'ArrowDown' ? 'first' : 'last')
      }}>{children}</button>
    {visible && createPortal(<div ref={surface} className={`lingnet-composer-popover lingnet-composer-menu${attachment ? ' attachment-menu' : ''}`}>
      <ul id={id} role="menu" aria-label={label} onKeyDown={moveMenuFocus}>
        {heading && <li className="lingnet-queue-menu-heading" role="presentation">{heading}</li>}
        {options.map(option => <li role="none" key={option.name}>
          <button type="button" role="menuitem" tabIndex={-1} onClick={() => {
            setOpen(false)
            anchor.current?.focus()
            if (active && !disabled) onAction(option.name)
          }}>{option.emphasized ? <strong>{option.label}</strong> : option.label}</button>
        </li>)}
      </ul>
      <span ref={arrow} className="lingnet-composer-arrow" aria-hidden="true" />
    </div>, document.body)}
  </>
}

export function LingnetAttachmentAction({ narrow, readonly, active, onFiles }: {
  narrow: boolean; readonly: boolean; active: boolean; onFiles(files: File[]): void
}) {
  const files = useRef<HTMLInputElement>(null)
  const photos = useRef<HTMLInputElement>(null)
  const camera = useRef<HTMLInputElement>(null)
  function pick(source: (typeof attachmentChoices)[number]['name']) {
    // Keep the native file picker within the user's click.
    if (!readonly && active) ({ photos, camera, files }[source]).current?.click()
  }
  function change(event: React.ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? [])
    event.currentTarget.value = ''
    if (!readonly && active && selected.length) onFiles(selected)
  }
  return <>
    <input ref={files} type="file" multiple hidden onChange={change} />
    {narrow ? <>
      <input ref={photos} type="file" accept="image/*" multiple hidden onChange={change} />
      <input ref={camera} type="file" accept="image/*" capture="environment" hidden onChange={change} />
      <ActionMenu active={active} disabled={readonly} label="添加附件" attachment options={attachmentChoices} onAction={pick}>＋</ActionMenu>
    </> : <button type="button" className="attach lingnet-composer-attach" disabled={readonly}
      title="添加图片或文件" aria-label="添加图片或文件" onClick={() => pick('files')}>＋</button>}
  </>
}

export function LingnetQueueAction({ readonly, active, onAction }: {
  readonly: boolean; active: boolean; onAction(action: QueueAction): void
}) {
  return <ActionMenu active={active} disabled={readonly} label="添加队列项" heading="添加队列项" options={queueChoices} onAction={onAction}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 5h9M4 11h9M4 17h9M18 7v10m-3-3 3 3 3-3" /></svg>
  </ActionMenu>
}

export function LingnetSendAction({ available, title, onSubmit }: {
  available: boolean; title?: string; onSubmit(): void
}) {
  return <button type="button" className="composer-action lingnet-composer-send" aria-label="发送" aria-disabled={!available}
    title={title} onClick={onSubmit}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20V4m-7 7 7-7 7 7" /></svg>
  </button>
}
