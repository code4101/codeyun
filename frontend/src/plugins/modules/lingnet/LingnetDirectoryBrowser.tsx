import React, { useCallback, useEffect, useRef, useState } from 'react'
import type { DirectoryView } from '@lingnet/folderDirectoryApi'
import { useScrollTail } from '@/components/useScrollTail'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import './lingnetFolderDialogs.css'

export function LingnetDirectoryBrowser({ api, signal, path, kind, close, pick, disabled, className }: {
  api: Pick<LingnetHostApi, 'directories'>; signal: AbortSignal; path: string; kind: 'file' | 'directory'
  close: () => void; pick: (path: string) => void; disabled?: boolean; className?: string
}) {
  const [view, setView] = useState<DirectoryView>()
  const [address, setAddress] = useState(path)
  const [query, setQuery] = useState('')
  const [selected, setSelected] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const revision = useRef(0)
  const scroll = useScrollTail('y')
  const file = kind === 'file'

  const load = useCallback(async (path: string, query = '') => {
    const ticket = ++revision.current
    setLoading(true); setError(''); setSelected(''); setQuery(query)
    try {
      const result = await api.directories(path, query, file)
      if (signal.aborted || revision.current !== ticket) return
      setView(result)
      setAddress(result.path)
      if (scroll.frame.current) scroll.frame.current.scrollTop = 0
    } catch (reason) {
      if (!signal.aborted && revision.current === ticket) setError(errorMessage(reason))
    } finally { if (!signal.aborted && revision.current === ticket) setLoading(false) }
  }, [api, file, scroll.frame, signal])

  useEffect(() => {
    void load(path)
    return () => { revision.current++ }
  }, [load, path])

  async function choose(path: string) {
    if (!view || !path || disabled || loading || error || signal.aborted) return
    if (file) {
      if (view.files?.some(entry => entry.path === path)) pick(path)
      return
    }
    const ticket = ++revision.current
    setLoading(true)
    try {
      const result = await api.directories(path)
      if (!signal.aborted && revision.current === ticket) pick(result.path)
    } catch (reason) {
      if (!signal.aborted && revision.current === ticket) setError(errorMessage(reason))
    } finally { if (!signal.aborted && revision.current === ticket) setLoading(false) }
  }

  return <AccessDialog title={file ? '选择文件' : '选择目录'} closeLabel="关闭目录浏览" onClose={close} className={className} actions={<>
    <button type="button" className="access-dialog-secondary" onClick={close}>取消</button>
    <button type="button" className="access-dialog-primary" disabled={disabled || loading || !!error || !view || (file && !selected)}
      onClick={() => void choose(selected || view?.path || '')}>{file ? '选择此文件' : '选择此目录'}</button>
  </>}>
    <form className="lingnet-path-form" onSubmit={event => { event.preventDefault(); void load(address.trim()) }}>
      <button type="button" aria-label="上一级" disabled={loading || !view?.parent}
        onClick={() => { if (view?.parent) void load(view.parent) }}>↑</button>
      <input aria-label="浏览路径" spellCheck={false} value={address} onChange={event => setAddress(event.currentTarget.value)} />
    </form>
    {!!view?.roots.length && <nav className="lingnet-path-roots" aria-label="根目录">{view.roots.map(root =>
      <button type="button" key={root.path} onClick={() => void load(root.path)}>{root.name}</button>)}</nav>}
    {(file || view?.truncated || query) && <form className="lingnet-path-form" onSubmit={event => {
      event.preventDefault(); void load(view?.path || address, query.trim())
    }}>
      <input aria-label="筛选当前目录" value={query} onChange={event => setQuery(event.currentTarget.value)} />
      <button type="submit">筛选</button>
    </form>}
    <div className="lingnet-directory-scroll" ref={scroll.frame} aria-busy={loading}>
      <div ref={scroll.body} className="lingnet-directory-list">
        {loading ? <p role="status">加载中…</p> : error ? <p role="alert">{error}</p> : <>
          {view?.directories.map(entry => <button type="button" key={entry.path}
            aria-pressed={!file && selected === entry.path} onClick={() => file ? void load(entry.path) : setSelected(entry.path)}
            onDoubleClick={() => { if (!file) void load(entry.path) }} onKeyDown={event => {
              if (!file && event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); void load(entry.path) }
            }}><svg className="lingnet-directory-icon" viewBox="0 0 20 20" aria-hidden="true">
              <path d="M2.5 6V4.5h5L9 6h8.5v10h-15V6Z" />
            </svg>{entry.name}</button>)}
          {view?.files?.map(entry => <button type="button" key={entry.path} aria-pressed={selected === entry.path}
            onClick={() => setSelected(entry.path)} onDoubleClick={() => void choose(entry.path)} onKeyDown={event => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) { event.preventDefault(); void choose(entry.path) }
            }}>{entry.name}</button>)}
          {view && !view.directories.length && !view.files?.length && <p>{query ? '无匹配项' : file ? '此目录没有可选文件或子目录' : '此目录没有子目录'}</p>}
          {view?.truncated && <p>仅显示部分结果，可按名称筛选。</p>}
        </>}
      </div>
    </div>
  </AccessDialog>
}
