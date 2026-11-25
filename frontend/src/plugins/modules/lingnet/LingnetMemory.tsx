import React, { useEffect, useImperativeHandle, useRef, useState } from 'react'
import type { MemoryFile, MemoryItem, MemoryView } from '@lingnet/memoryApi'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetMarkdownFile, type LingnetMarkdownFileHandle } from './LingnetMarkdownFile'
import { pathContains, SessionDocumentDetail, type SessionDocumentContext } from './LingnetSessionDocument'
import './lingnetMemory.css'

const selectedKey = 'lingnet:memory'

function initialSelection() {
  try { return localStorage.getItem(selectedKey) ?? '' } catch { return '' }
}

export default function LingnetMemory({ api, signal, context }: {
  api: LingnetHostApi; signal: AbortSignal; context?: SessionDocumentContext
}) {
  const { cwd, agent, mode } = context ?? {}
  const [view, setView] = useState<MemoryView>()
  const [viewError, setViewError] = useState('')
  const [query, setQuery] = useState('')
  const [selectedId, setSelectedId] = useState(initialSelection)
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set())
  const [detail, setDetail] = useState<{ id: string; path: string; file: MemoryFile }>()
  const [fileError, setFileError] = useState('')
  const [actionError, setActionError] = useState('')
  const [viewRetry, retryView] = useState(0)
  const [fileRetry, retryFile] = useState(0)
  const [changing, setChanging] = useState(false)
  const [saving, setSaving] = useState(false)
  const busy = changing || saving
  const document = useRef<LingnetMarkdownFileHandle>(null)
  const pending = useRef(false)
  const viewRequest = useRef(0)
  const agents = (view?.agents ?? []).filter(item => !agent || item.key === agent).map(item => ({
    ...item,
    groups: item.groups.filter(group => !mode || group.key.endsWith('/instructions') === (mode === 'instructions')),
  }))
  const entries = agents.flatMap(agent => agent.groups.flatMap(group => group.items.map(item => ({ item, agent }))))
  const selected = entries.find(entry => entry.item.id === selectedId) ?? entries[0]
  const id = selected?.item.id
  const path = selected?.item.path
  const file = detail?.id === id && detail?.path === path ? detail?.file : undefined

  useEffect(() => {
    if (!id) return
    try { localStorage.setItem(selectedKey, id) } catch { /* Storage is optional. */ }
  }, [id])

  useEffect(() => {
    const request = ++viewRequest.current
    const current = () => request === viewRequest.current && !signal.aborted
    setViewError('')
    void api.memories(cwd).then(next => { if (current()) setView(next) })
      .catch(error => { if (current()) setViewError(errorMessage(error)) })
    return () => { viewRequest.current++ }
  }, [api, signal, cwd, viewRetry])

  useEffect(() => {
    if (id === undefined || path === undefined) return
    let live = true
    setFileError('')
    setDetail(undefined)
    void api.memoryFile(id).then(next => { if (live && !signal.aborted) setDetail({ id, path, file: next }) })
      .catch(error => { if (live && !signal.aborted) setFileError(errorMessage(error)) })
    return () => { live = false }
  }, [api, signal, id, path, fileRetry])

  const canLeave = () => !busy && (document.current?.confirmLeave() ?? true)
  useImperativeHandle(context?.leave, () => canLeave)

  function select(nextId: string) {
    if (!nextId || nextId === id || !canLeave()) return
    setSelectedId(nextId)
    setActionError('')
  }

  async function write(action: () => Promise<void>) {
    if (pending.current || saving || signal.aborted) return
    viewRequest.current++
    pending.current = true
    setChanging(true)
    setActionError('')
    try { await action() }
    catch (error) { if (!signal.aborted) setActionError(errorMessage(error)) }
    finally {
      pending.current = false
      if (!signal.aborted) setChanging(false)
    }
  }

  function toggleItem(item: MemoryItem, enabled: boolean) {
    if (item.id === id && !canLeave()) return
    void write(async () => { setView(await api.setMemoryEnabled(item.id, enabled)) })
  }

  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  const relevant = (title?: string) => Number(!!cwd && !!title && pathContains(title, cwd))
  const filtered = agents.map(agent => ({ ...agent, groups: [...agent.groups]
    .sort((left, right) => relevant(right.title) - relevant(left.title)).map(group => ({
    ...group, items: group.items.filter(item => words.every(word =>
      `${item.name} ${item.description} ${item.slug ?? ''}`.toLowerCase().includes(word))),
  })).filter(group => group.items.length) }))

  const matchesSelected = filtered.some(agent => agent.groups.some(group => group.items.some(item => item.id === id)))
  const search = <input type="search" aria-label="搜索记忆" placeholder="搜索记忆" value={query}
    onChange={event => setQuery(event.target.value)} />

  return <div className="lingnet-memory">
    <aside className="lingnet-memory-sidebar" aria-label="记忆列表">
      {search}
      <div className="lingnet-memory-scroll">
        {filtered.map(agent => <section key={agent.key}>
          <h3>{agent.label}</h3>
          {agent.switches.map(setting => <label key={setting.key} className="lingnet-memory-switch" title={setting.hint}>
            <input type="checkbox" role="switch" checked={setting.enabled} disabled={busy}
              onChange={event => {
                if (!canLeave()) return
                const enabled = event.target.checked
                void write(async () => { setView(await api.setMemorySwitch(setting.key, enabled)) })
              }} />
            {setting.label}
          </label>)}
          {agent.groups.map(group => {
            const closed = !words.length && folded.has(group.key)
            return <div key={group.key}>
              <button type="button" className="lingnet-memory-group" title={group.title} aria-expanded={!closed}
                onClick={() => setFolded(previous => {
                  const next = new Set(previous)
                  if (!next.delete(group.key)) next.add(group.key)
                  return next
                })}>
                <span aria-hidden="true">{closed ? '›' : '⌄'}</span> {group.label}
                <small>{group.count ?? group.items.length}</small>
              </button>
              {!closed && group.items.map(item => <div key={item.id} className="lingnet-memory-row" data-selected={item.id === id}>
                {item.toggle && <input type="checkbox" role="switch" aria-label={`启用 ${item.name}`} checked={item.enabled}
                  disabled={busy} onChange={event => toggleItem(item, event.target.checked)} />}
                <button type="button" aria-current={item.id === id} disabled={busy}
                  title={item.description || item.path} onClick={() => select(item.id)}>{item.name}</button>
                {item.type && <small>{view?.types[item.type] ?? item.type}</small>}
              </div>)}
            </div>
          })}
          {!agent.groups.length && <p>{words.length ? '没有匹配的记忆' : '还没有记忆'}</p>}
        </section>)}
      </div>
    </aside>
    <SessionDocumentDetail context={context}><section className="lingnet-memory-detail" aria-label={mode === 'instructions' ? '指令详情' : '记忆详情'}>
      {!context && <div className="lingnet-memory-picker">
        {search}
        <select aria-label="选择记忆" value={id ?? ''} disabled={busy || !entries.length} onChange={event => select(event.target.value)}>
          {!entries.length && <option value="">暂无记忆</option>}
          {selected && !matchesSelected && <option value={id} hidden>{selected.item.name}</option>}
          {filtered.map(agent => agent.groups.map(group => <optgroup key={group.key} label={`${agent.label} · ${group.label}`}>
            {group.items.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </optgroup>))}
        </select>
      </div>}
      {viewError && <p role="alert">{viewError} <button type="button" onClick={() => retryView(value => value + 1)}>重试</button></p>}
      {actionError && <p role="alert">{actionError}</p>}
      {selected && <>
        <header>
          <h3>{selected.item.name}</h3>
          <small>{selected.agent.label}{selected.item.type && ` · ${view?.types[selected.item.type] ?? selected.item.type}`}</small>
          {!selected.item.enabled && <small>已关闭</small>}
          {selected.item.description && <p>{selected.item.description}</p>}
          <p className="lingnet-memory-path">{path}</p>
        </header>
        {!context && <div className="lingnet-memory-mobile-switch">
          {selected.item.toggle && <label className="lingnet-memory-switch">
            <input type="checkbox" role="switch" checked={selected.item.enabled} disabled={busy}
              onChange={event => toggleItem(selected.item, event.target.checked)} />启用 {selected.item.name}
          </label>}
        </div>}
        {fileError ? <p role="alert">{fileError} <button type="button" onClick={() => retryFile(value => value + 1)}>重试</button></p>
          : !file ? <p role="status">正在读取记忆…</p>
            : <LingnetMarkdownFile ref={document} file={file} signal={signal} disabled={changing}
              outlineTarget={context?.active ? context.outlineTarget : undefined}
              onSaving={setSaving} onSave={async (text, mtime) => {
                if (id === undefined || path === undefined) return
                setActionError('')
                const saved = await api.saveMemoryFile(id, text, mtime)
                setDetail({ id, path, file: saved })
                retryView(value => value + 1)
              }} />}
      </>}
      {!selected && !viewError && <p role="status">{view ? '选一条记忆查看' : '正在加载记忆…'}</p>}
    </section></SessionDocumentDetail>
  </div>
}
