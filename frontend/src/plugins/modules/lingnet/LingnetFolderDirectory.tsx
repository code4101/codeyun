import React, { useEffect, useRef, useState } from 'react'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { useScrollTail } from '@/components/useScrollTail'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetDirectoryBrowser } from './LingnetDirectoryBrowser'

const pathKey = (path: string) => /^[a-z]:/i.test(path) ? path.replace(/\\/g, '/').replace(/\/+$/, '').toLowerCase() : path.replace(/\/+$/, '')
const unique = (paths: string[]) => [...new Map(paths.filter(Boolean).map(path => [pathKey(path), path])).values()]
function recentPaths(key?: string): string[] {
  if (!key) return []
  try {
    const rows: unknown = JSON.parse(localStorage.getItem(key) || '[]')
    return Array.isArray(rows) ? rows.filter((path): path is string => typeof path === 'string').slice(0, 10) : []
  } catch { return [] }
}

export default function LingnetFolderDirectory({ api, signal, label, path, viewerId, close, save }: {
  api: LingnetHostApi; signal: AbortSignal; label: string; path: string; viewerId?: string
  close: () => void; save: (path: string) => void
}) {
  const key = viewerId && `lingnet:directories:v2:recent:${encodeURIComponent(viewerId)}`
  const [recent, setRecent] = useState(() => recentPaths(key))
  const [projects, setProjects] = useState<string[]>([])
  const [address, setAddress] = useState(path)
  const [browsing, setBrowsing] = useState<string>()
  const [choices, setChoices] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const revision = useRef(0)
  const scroll = useScrollTail('y')
  const common = unique([path, ...projects]).slice(0, 20)
  const recents = recent.filter(item => !common.some(value => pathKey(value) === pathKey(item)))

  useEffect(() => { setAddress(path) }, [path])
  useEffect(() => {
    let live = true
    void api.projectDirectories().then(result => {
      if (live && !signal.aborted) setProjects(result.paths)
    }).catch(() => {})
    return () => { live = false; revision.current++ }
  }, [api, signal])

  function apply(path: string) {
    if (signal.aborted) return
    setAddress(path)
    if (path) {
      const next = unique([path, ...recent]).slice(0, 10)
      setRecent(next)
      try { if (key) localStorage.setItem(key, JSON.stringify(next)) } catch { /* Browser storage is optional. */ }
    }
    save(path)
  }

  async function validate(path: string) {
    if (signal.aborted || loading || !path) return
    setLoading(true); setChoices(false); setError(''); setAddress(path)
    const ticket = ++revision.current
    try {
      const result = await api.directories(path)
      if (!signal.aborted && revision.current === ticket) apply(result.path)
    } catch (reason) {
      if (!signal.aborted && revision.current === ticket) setError(errorMessage(reason))
    } finally { if (!signal.aborted && revision.current === ticket) setLoading(false) }
  }

  return <>
    <AccessDialog title="工作目录" closeLabel="关闭工作目录" onClose={close} actions={<>
      {path && <button type="button" className="access-dialog-secondary" disabled={loading} onClick={() => { setError(''); apply('') }}>清除默认目录</button>}
      <button type="button" className="access-dialog-primary" onClick={close}>完成</button>
    </>}>
      <p className="access-dialog-note">{label} · 新会话的默认目录</p>
      <form className="lingnet-path-form" aria-label="工作目录" onSubmit={event => {
        event.preventDefault(); void validate(address.trim())
      }}>
        <input aria-label="目录路径" spellCheck={false} value={address} disabled={loading} placeholder="输入完整路径，回车应用"
          onChange={event => { setAddress(event.currentTarget.value); setError('') }} />
        <button type="button" aria-label="常用和最近目录" aria-expanded={choices} disabled={loading} onClick={() => setChoices(open => !open)}>⌄</button>
        <button type="button" aria-label="浏览本机目录" disabled={loading} onClick={() => { setChoices(false); setBrowsing(address) }}>…</button>
      </form>
      <div className="lingnet-directory-scroll lingnet-path-options" hidden={!choices} ref={scroll.frame}>
        <div className="lingnet-directory-list" ref={scroll.body}>
          {([['常用', common], ['最近', recents]] as const).map(([name, paths]) => paths.length > 0 && <section key={name} aria-label={name}>
            <h3>{name}</h3>{paths.map(path => <button type="button" key={path} title={path} onClick={() => void validate(path)}>{path}</button>)}
          </section>)}
          {!common.length && !recents.length && <p>暂无记录</p>}
        </div>
      </div>
      {loading && <p role="status">正在确认目录…</p>}
      {error && <p role="alert" className="access-dialog-error">{error}</p>}
    </AccessDialog>
    {browsing !== undefined && <LingnetDirectoryBrowser api={api} signal={signal} path={browsing} kind="directory"
      close={() => setBrowsing(undefined)} pick={path => { setBrowsing(undefined); setError(''); apply(path) }} />}
  </>
}
