import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import { LingnetDirectoryBrowser } from './LingnetDirectoryBrowser'
import { directoryHistoryKey, directoryPathKey, recentPaths, uniqueDirectories } from './lingnetDirectoryHistory'
import type { LingnetHostApi } from './lingnetHostApi'
import { useConversationPopover } from './useConversationPopover'
import './lingnetConversationDirectory.css'

export default function LingnetConversationDirectory({ api, signal, getUserId, path, readonly, note, onPick }: {
  api: Pick<LingnetHostApi, 'directories' | 'projectDirectories'>
  signal: AbortSignal; getUserId(): number | undefined
  path: string; readonly: boolean; note?: string; onPick(path: string): void
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [choiceOpen, setChoiceOpen] = useState(false)
  const [address, setAddress] = useState(path)
  const [browsePath, setBrowsePath] = useState<string>()
  const [projects, setProjects] = useState<string[]>([])
  const [recent, setRecent] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const revision = useRef(0)
  const historyKey = useRef<string | undefined>(undefined)
  const disabled = useRef(readonly)
  const anchor = useRef<HTMLButtonElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const arrow = useRef<HTMLSpanElement>(null)
  const choicesAnchor = useRef<HTMLButtonElement>(null)
  const choicesPanel = useRef<HTMLDivElement>(null)
  const common = uniqueDirectories([path, ...projects]).slice(0, 20)
  const recents = recent.filter(item => !common.some(entry => directoryPathKey(entry) === directoryPathKey(item)))
  const name = path.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || path || '工作目录'
  const readHistoryKey = () => {
    const userId = getUserId()
    return directoryHistoryKey(userId === undefined ? undefined : `codeyun-account:${userId}`)
  }

  useConversationPopover(open, anchor, panel, 'top-start', arrow)
  useConversationPopover(choiceOpen && open, choicesAnchor, choicesPanel, 'bottom-start')
  useLayoutEffect(() => { disabled.current = readonly }, [readonly])
  useLayoutEffect(() => () => { revision.current++ }, [])

  function close() {
    revision.current++
    setChoiceOpen(false)
    setOpen(false)
  }

  useEffect(() => {
    if (!open) return
    function pointer(event: PointerEvent) {
      if (!(event.target instanceof Node)) return
      if (!panel.current?.contains(event.target) && !anchor.current?.contains(event.target)) close()
      else if (!choicesPanel.current?.contains(event.target) && !choicesAnchor.current?.contains(event.target)) setChoiceOpen(false)
    }
    function keyboard(event: KeyboardEvent) {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      if (choiceOpen) { setChoiceOpen(false); choicesAnchor.current?.focus() }
      else { close(); anchor.current?.focus() }
    }
    document.addEventListener('pointerdown', pointer)
    // Close this popover before the workbench handles Escape on its tool panel.
    document.addEventListener('keydown', keyboard, true)
    return () => {
      document.removeEventListener('pointerdown', pointer)
      document.removeEventListener('keydown', keyboard, true)
    }
  }, [open, choiceOpen])

  function show() {
    if (open) { close(); return }
    const ticket = ++revision.current
    historyKey.current = readHistoryKey()
    setRecent(recentPaths(historyKey.current))
    setAddress(path)
    setError('')
    setLoading(false)
    setOpen(true)
    void api.projectDirectories().then(result => {
      if (!signal.aborted && revision.current === ticket) setProjects(result.paths)
    }).catch(() => {})
  }

  function accept(next: string) {
    if (signal.aborted || disabled.current) return
    const key = readHistoryKey()
    if (key && key === historyKey.current) {
      try { localStorage.setItem(key, JSON.stringify(uniqueDirectories([next, ...recent]).slice(0, 10))) }
      catch { /* Browser storage is optional. */ }
    }
    close()
    onPick(next)
  }

  async function choose(next: string) {
    if (signal.aborted || readonly || loading || !next) return
    const ticket = ++revision.current
    setLoading(true)
    setChoiceOpen(false)
    setError('')
    setAddress(next)
    try {
      const result = await api.directories(next)
      if (revision.current === ticket) accept(result.path)
    } catch (reason) {
      if (!signal.aborted && revision.current === ticket) setError(errorMessage(reason))
    } finally { if (!signal.aborted && revision.current === ticket) setLoading(false) }
  }

  return <>
    <button ref={anchor} className="cwd lingnet-cwd" type="button" title={path} aria-expanded={open}
      aria-controls={open ? id : undefined} onClick={show}>{name}</button>
    {open && createPortal(<div id={id} ref={panel} className="lingnet-cwd-panel" role="dialog" aria-label="工作目录">
      <form className="lingnet-cwd-form" aria-label="工作目录" onSubmit={event => {
        event.preventDefault()
        void choose(address.trim())
      }}>
        <input aria-label="目录路径" value={address} readOnly={readonly} disabled={loading} spellCheck={false}
          title="输入完整路径，回车应用" placeholder="输入完整路径，回车应用"
          onChange={event => { setAddress(event.currentTarget.value); setError('') }} />
        <button ref={choicesAnchor} type="button" aria-label="常用和最近目录" title="常用和最近目录"
          className="lingnet-cwd-options-toggle" disabled={readonly || loading} aria-expanded={choiceOpen}
          onClick={() => setChoiceOpen(!choiceOpen)}>⌄</button>
        {choiceOpen && !readonly && <div ref={choicesPanel} className="lingnet-cwd-options">
          {([['常用', common], ['最近', recents]] as const).map(([group, paths]) => !!paths.length &&
            <section key={group} aria-label={group}>
              <div>{group}</div>
              {paths.map(value => <button key={value} type="button" title={value} onClick={() => void choose(value)}>{value}</button>)}
            </section>)}
          {!common.length && !recents.length && <p>暂无记录</p>}
        </div>}
        <button type="button" aria-label="浏览本机目录" title="浏览本机目录" disabled={readonly || loading}
          onClick={() => { setBrowsePath(address || path); close() }}>…</button>
      </form>
      {error && <p className="lingnet-cwd-error" role="alert">{error}</p>}
      {note && <p>{note}</p>}
      <span ref={arrow} className="lingnet-cwd-arrow" aria-hidden="true" />
    </div>, document.body)}
    {browsePath !== undefined && createPortal(<LingnetDirectoryBrowser api={api} signal={signal} path={browsePath}
      kind="directory" className="lingnet-cwd-browser" disabled={readonly} close={() => setBrowsePath(undefined)}
      pick={value => { setBrowsePath(undefined); accept(value) }} />, document.body)}
  </>
}
