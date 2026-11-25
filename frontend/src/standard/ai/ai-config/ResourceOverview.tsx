import React, { useEffect, useRef, useState, type PointerEvent } from 'react'
import { saveAiChatHiddenModels, saveAiChatModelChannelOrder } from '@/api/aiChat'
import type { AccountSession } from '@/features/account/accountSession'
import { loadCatalog, type CatalogState } from './catalogState'
import { buildResourceGroups, type ResourceRow } from './resourceModels'

export default function ResourceOverview({ account, openProvider }: {
  account: AccountSession
  openProvider: (id: string) => void
}) {
  const signedIn = Boolean(account.getSnapshot().token)
  const [catalog, setCatalog] = useState<CatalogState>()
  const [error, setError] = useState('')
  const [retry, setRetry] = useState(0)
  const [saving, setSaving] = useState(false)
  const scope = useRef<AbortSignal | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    const generation = account.getGeneration()
    scope.current = signal
    const stop = account.subscribe(() => {
      if (account.getGeneration() !== generation) controller.abort()
    })
    setError('')
    void loadCatalog(signedIn, signal).then(result => {
      if (!signal.aborted) setCatalog(result)
    }).catch(() => {
      if (!signal.aborted) setError('无法读取模型目录。')
    })
    return () => { stop(); controller.abort() }
  }, [account, retry, signedIn])

  async function save(next: CatalogState, request: () => Promise<Partial<CatalogState>>) {
    const signal = scope.current
    if (!signedIn || !signal || signal.aborted || saving) return
    const previous = catalog
    setCatalog(next)
    setSaving(true)
    setError('')
    try {
      const confirmed = await request()
      if (!signal.aborted) setCatalog({ ...next, ...confirmed })
    } catch {
      if (!signal.aborted) {
        setCatalog(previous)
        setError('未能保存显示设置，请重试。')
      }
    } finally {
      if (!signal.aborted) setSaving(false)
    }
  }

  if (!catalog) return error
    ? <p role="alert">{error} <button type="button" onClick={() => setRetry(value => value + 1)}>重试</button></p>
    : <p role="status">正在读取模型目录…</p>

  const groups = buildResourceGroups(catalog.providers, catalog.hiddenModels, catalog.priority)
  return <section className="ai-resource-catalog" aria-label="模型聚合目录">
    <p className="ai-config-caption" aria-live="polite">共 {groups.reduce((total, group) => total + group.rows.length, 0)} 个模型</p>
    {error && <p role="alert">{error}</p>}
    {!groups.length ? <p>暂无可显示的模型</p> : <table>
      <thead><tr><th scope="col">厂家</th><th scope="col">模型</th><th scope="col">渠道</th></tr></thead>
      {groups.map(group => {
        const [head, ...rest] = group.rows
        const cells = (row: ResourceRow) => <><td>{row.label}</td><td><ChannelRow row={row} sortable={signedIn && !saving}
          select={openProvider} reorder={ids => {
            const priority = { ...catalog.priority, [row.key]: ids }
            void save({ ...catalog, priority }, async () => ({ priority: (await saveAiChatModelChannelOrder(priority)).items }))
          }} /></td></>
        return <tbody key={group.vendor}>
          <tr><th scope="rowgroup" rowSpan={group.rows.length || 1}>
            <div className="ai-resource-vendor">{group.vendor}
              {signedIn && <details><summary aria-label={`${group.vendor} 选择显示的模型`}>⚙</summary>
                <div className="ai-model-filter">
                  {group.allRows.map(model => <label key={model.key}>
                    <input type="checkbox" checked={!catalog.hiddenModels.includes(model.key)} disabled={saving}
                      onChange={event => {
                        const hiddenModels = catalog.hiddenModels.filter(key => key !== model.key)
                        if (!event.currentTarget.checked) hiddenModels.push(model.key)
                        void save({ ...catalog, hiddenModels }, async () => ({ hiddenModels: (await saveAiChatHiddenModels(hiddenModels)).items }))
                      }} />{model.label}
                  </label>)}
                </div>
              </details>}
            </div>
          </th>{head ? cells(head) : <><td /><td /></>}</tr>
          {rest.map(row => <tr key={row.key}>{cells(row)}</tr>)}
        </tbody>
      })}
    </table>}
  </section>
}

function ChannelRow({ row, sortable, select, reorder }: {
  row: ResourceRow
  sortable: boolean
  select: (id: string) => void
  reorder: (ids: string[]) => void
}) {
  const [target, setTarget] = useState('')
  const drag = useRef<{ id: string; x: number; y: number; moved: boolean } | null>(null)
  const ignoreClick = useRef(false)
  const ids = row.channels.map(channel => channel.providerId)
  const draggable = sortable && ids.length > 1

  function move(from: number, to: number) {
    if (to < 0 || to >= ids.length || from === to) return
    const next = [...ids]
    next.splice(to, 0, ...next.splice(from, 1))
    reorder(next)
  }

  function dropTarget(event: PointerEvent<HTMLButtonElement>) {
    const hit = document.elementFromPoint(event.clientX, event.clientY)?.closest<HTMLButtonElement>('[data-channel-id]')
    return hit?.parentElement === event.currentTarget.parentElement ? hit?.dataset.channelId ?? '' : ''
  }

  return <div className="ai-resource-channels">
    {row.channels.map((channel, index) => <button key={channel.providerId} type="button"
      className="ai-resource-channel" data-channel-id={channel.providerId} data-available={channel.available}
      data-draggable={draggable} data-target={target === channel.providerId}
      title={`${channel.label}${channel.available ? '' : '（不可用）'}${draggable ? ' · 拖动或按 Alt 与方向键调整优先级' : ''}`}
      onPointerDown={event => {
        if (!draggable || !event.isPrimary || event.button !== 0) return
        ignoreClick.current = false
        drag.current = { id: channel.providerId, x: event.clientX, y: event.clientY, moved: false }
        event.currentTarget.setPointerCapture(event.pointerId)
      }}
      onPointerMove={event => {
        const active = drag.current
        if (!active) return
        if (!active.moved && Math.hypot(event.clientX - active.x, event.clientY - active.y) < 5) return
        active.moved = true
        setTarget(dropTarget(event))
      }}
      onPointerUp={event => {
        const active = drag.current
        if (active?.moved) {
          ignoreClick.current = true
          move(ids.indexOf(active.id), ids.indexOf(dropTarget(event)))
        }
        drag.current = null
        setTarget('')
      }}
      onPointerCancel={() => { drag.current = null; setTarget('') }}
      onClick={() => {
        if (!ignoreClick.current) select(channel.providerId)
        ignoreClick.current = false
      }}
      onKeyDown={event => {
        if (!draggable || !event.altKey || !['ArrowLeft', 'ArrowRight'].includes(event.key)) return
        event.preventDefault()
        move(index, index + (event.key === 'ArrowLeft' ? -1 : 1))
      }}>{channel.label}</button>)}
  </div>
}
