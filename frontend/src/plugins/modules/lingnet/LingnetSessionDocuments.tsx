import React, { useCallback, useEffect, useRef, useState } from 'react'
import type { SessionDocument, SessionDocumentKind } from '@lingnet/sessionDocumentsApi'
import { registerContextMenuSurface } from '@lingnet/workbench/contextMenu'
import { openBlob } from '@lingnet/chat/localFiles'
import { errorMessage } from '@/api/httpErrors'
import { LingnetDirectoryBrowser } from './LingnetDirectoryBrowser'
import { LingnetDocumentMenu, type DocumentMenuTarget } from './LingnetDocumentMenu'
import type { LingnetHostApi } from './lingnetHostApi'
import './lingnetSessionDocuments.css'

interface Props {
  api: LingnetHostApi; signal: AbortSignal; ai: string; sessionId: string; cwd: string
  active: boolean; surface?: HTMLElement
}

/** This view is keyed and authorized by the session host. The outline remains a sibling. */
export default function LingnetSessionDocuments({ api, signal, ai, sessionId, cwd, active, surface }: Props) {
  const [rows, setRows] = useState<SessionDocument[]>([])
  const [loading, setLoading] = useState(false)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [readError, setReadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [browser, setBrowser] = useState<{ kind: SessionDocumentKind; path: string }>()
  const [menu, setMenu] = useState<DocumentMenuTarget>()
  const life = useRef<AbortController | undefined>(undefined)
  const reads = useRef(false)
  const started = useRef(false)
  const writing = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    life.current = controller
    return () => { controller.abort(); started.current = false; reads.current = false }
  }, [])

  const reload = useCallback(async () => {
    const request = life.current?.signal
    if (!request || request.aborted || signal.aborted || reads.current) return
    reads.current = true
    setLoading(true)
    setReadError('')
    try {
      const next = await api.sessionDocuments(ai, sessionId)
      if (!request.aborted && !signal.aborted) { setRows(next); setLoaded(true) }
    } catch (reason) {
      if (!request.aborted && !signal.aborted) setReadError(errorMessage(reason))
    } finally {
      if (!request.aborted && !signal.aborted) { reads.current = false; setLoading(false) }
    }
  }, [ai, api, sessionId, signal])

  useEffect(() => {
    if (!active) { setBrowser(undefined); setMenu(undefined); return }
    if (started.current) return
    started.current = true
    void reload()
  }, [active, reload])

  useEffect(() => {
    if (!surface || !active || !loaded || loading || busy || signal.aborted) return
    const dispose = registerContextMenuSurface(surface)
    const show = (target: EventTarget | null, x?: number, y?: number) => {
      const row = target instanceof Element ? target.closest<HTMLElement>('[data-document-path]') : null
      const origin = row && surface.contains(row) ? row : surface
      const bounds = origin.getBoundingClientRect()
      setMenu({ origin, path: row?.dataset.documentPath, x: x ?? bounds.left + 6, y: y ?? bounds.bottom })
    }
    const context = (event: MouseEvent) => {
      if (event.defaultPrevented || (event.target instanceof Element && event.target.closest('[data-context-menu-native]'))) return
      event.preventDefault()
      event.stopPropagation()
      const keyboard = !event.clientX && !event.clientY && event.button === 0
      show(event.target, keyboard ? undefined : event.clientX, keyboard ? undefined : event.clientY)
    }
    const keyboard = (event: KeyboardEvent) => {
      if (event.key !== 'ContextMenu' && !(event.shiftKey && event.key === 'F10')) return
      if (event.defaultPrevented) return
      event.preventDefault()
      event.stopPropagation()
      show(event.target)
    }
    surface.addEventListener('contextmenu', context)
    surface.addEventListener('keydown', keyboard)
    return () => {
      dispose()
      surface.removeEventListener('contextmenu', context)
      surface.removeEventListener('keydown', keyboard)
    }
  }, [active, busy, loaded, loading, signal, surface])

  async function update(action: () => Promise<unknown>) {
    const request = life.current?.signal
    if (!active || !loaded || reads.current || writing.current || signal.aborted || !request || request.aborted) return
    writing.current = true
    setBusy(true)
    setActionError('')
    try {
      await action()
      if (!request.aborted && !signal.aborted) await reload()
    } catch (reason) {
      if (!request.aborted && !signal.aborted) setActionError(errorMessage(reason))
    } finally {
      if (!request.aborted && !signal.aborted) { writing.current = false; setBusy(false) }
    }
  }

  function pick(path: string) {
    if (!browser) return
    const { kind } = browser
    setBrowser(undefined)
    void update(() => api.addSessionDocument(ai, sessionId, path, kind))
  }

  async function open(item: SessionDocument) {
    if (item.kind === 'directory') { setBrowser({ kind: 'file', path: item.path }); return }
    const request = life.current?.signal
    if (!request || request.aborted || signal.aborted) return
    setActionError('')
    try {
      await openBlob(async () => {
        const blob = await api.chatLocalBlob(item.path, request)
        request.throwIfAborted()
        signal.throwIfAborted()
        return blob
      }, item.name, true)
    } catch (reason) {
      if (!request.aborted && !signal.aborted) setActionError(errorMessage(reason))
    }
  }

  const closeMenu = useCallback(() => setMenu(undefined), [])
  const selected = menu?.path && rows.find(item => item.path === menu.path)
  return <section className="lingnet-session-documents" aria-label="会话文件" aria-busy={busy || loading}>
    {rows.length > 0 && <h3>会话文件</h3>}
    {rows.map(item => <button key={item.path} type="button" className="lingnet-document-row"
      data-document-path={item.path} title={`${item.kind === 'directory' ? '浏览目录' : '下载文件'}：${item.path}`}
      onClick={() => void open(item)}>
      <svg viewBox="0 0 20 20" aria-hidden="true"><path d={item.kind === 'directory'
        ? 'M2.5 6V4.5h5L9 6h8.5v10h-15V6Z' : 'M5 2.5h6l4 4v11H5zM11 2.5v4h4'} /></svg>
      <span>{item.name}</span>
    </button>)}
    {readError ? <p role="alert">{readError}{' '}<button type="button" onClick={() => void reload()}>重试</button></p>
      : loading && !loaded ? <p role="status">加载中…</p>
        : loaded && !rows.length && <p>右键或长按，添加会话文件或目录</p>}
    {actionError && <p role="alert">{actionError}</p>}
    {active && menu && <LingnetDocumentMenu target={menu} close={closeMenu}
      add={kind => { closeMenu(); setBrowser({ kind, path: cwd }) }}
      remove={selected ? () => { closeMenu(); void update(() => api.removeSessionDocument(ai, sessionId, selected.path)) } : undefined} />}
    {active && browser && <LingnetDirectoryBrowser api={api} signal={signal} {...browser} disabled={busy || loading}
      close={() => setBrowser(undefined)} pick={pick} />}
  </section>
}
