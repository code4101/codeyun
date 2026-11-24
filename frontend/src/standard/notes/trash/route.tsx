import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { notifyNoteRestored, restoreNoteResource } from '@/api/noteTrash'
import { restoreNoteSheet, restoreWorkbook } from '@/api/noteSheets'
import type { ReactRouteServices } from '@/router/reactRoute'
import { formatTrashDate, loadTrashRows, trashLabels, type TrashRow } from './trashRows'
import './trash.css'

export default function NotesTrashPage({ account }: ReactRouteServices) {
  const { token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  return <NotesTrash key={generation} account={account} generation={generation} signedIn={Boolean(token)} />
}

function NotesTrash({ account, generation, signedIn }: { account: ReactRouteServices['account']; generation: number; signedIn: boolean }) {
  const [rows, setRows] = useState<TrashRow[]>([])
  const [loading, setLoading] = useState(true)
  const [restoring, setRestoring] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const readRequest = useRef<AbortController | null>(null)
  const writeRequest = useRef<AbortController | null>(null)

  const reload = useCallback(async () => {
    readRequest.current?.abort()
    const request = new AbortController()
    readRequest.current = request
    setLoading(true)
    setError('')
    try {
      const loaded = await loadTrashRows(signedIn, request.signal)
      if (!request.signal.aborted) setRows(loaded)
    } catch {
      if (!request.signal.aborted) setError('加载回收站失败，请重试。')
    } finally {
      if (readRequest.current === request) {
        readRequest.current = null
        setLoading(false)
      }
      request.abort()
    }
  }, [signedIn])

  useEffect(() => {
    void reload()
    return () => {
      readRequest.current?.abort()
      readRequest.current = null
      writeRequest.current?.abort()
      writeRequest.current = null
    }
  }, [reload])

  async function restore(row: TrashRow) {
    if (writeRequest.current || readRequest.current) return
    const request = new AbortController()
    writeRequest.current = request
    setRestoring(row.key)
    setError('')
    setNotice('')
    try {
      if (row.kind === 'note') {
        const note = await restoreNoteResource(row.id, request.signal)
        if (request.signal.aborted || account.getGeneration() !== generation) return
        notifyNoteRestored(note)
      } else if (row.kind === 'workbook') {
        await restoreWorkbook(row.id, request.signal)
      } else {
        await restoreNoteSheet(row.id, request.signal)
      }
      if (request.signal.aborted || account.getGeneration() !== generation) return
      setRows(previous => previous.filter(item => item.key !== row.key))
      setNotice('已恢复')
      await reload()
    } catch {
      if (!request.signal.aborted) setError(`恢复${trashLabels[row.kind]}失败，请重试。`)
    } finally {
      if (writeRequest.current === request) {
        writeRequest.current = null
        setRestoring('')
      }
    }
  }

  return (
    <div className="notes-trash-page">
      <header className="trash-header">
        <div className="trash-heading"><h1>回收站</h1><div className="trash-count">{rows.length} 个资源</div></div>
        <div className="trash-actions">
          <button type="button" disabled={loading || Boolean(restoring)} onClick={() => void reload()}>刷新</button>
          <button type="button" onClick={() => window.history.back()}>返回</button>
        </div>
      </header>
      {error ? <p className="trash-feedback trash-error" role="alert">{error}</p>
        : notice && <p className="trash-feedback" role="status">{notice}</p>}

      <section className="trash-table" aria-label="回收站资源" aria-busy={loading}>
        {rows.length ? (
          <div className="trash-table-scroll" tabIndex={0} aria-label="回收站列表">
            <table className="trash-table-inner">
              <thead><tr>
                <th scope="col">资源</th><th scope="col">类型</th><th scope="col">位置</th><th scope="col">删除时间</th>
                <th scope="col">操作</th><th scope="col" className="trash-spacer-cell" aria-hidden="true" />
              </tr></thead>
              <tbody>{rows.map(row => (
                <tr key={row.key} className="trash-row">
                  <td><div className="trash-name-cell"><span className="trash-subtitle">#{row.id}</span>
                    <span className="trash-title" title={row.title}>{row.title}</span></div></td>
                  <td className="trash-kind">{trashLabels[row.kind]}</td>
                  <td className="trash-context" title={row.context}>{row.context}</td>
                  <td className="trash-deleted-at">{formatTrashDate(row.deletedAt)}</td>
                  <td><button type="button" aria-label={`恢复${row.title}`} disabled={loading || Boolean(restoring)}
                    onClick={() => void restore(row)}>{restoring === row.key ? '恢复中…' : '恢复'}</button></td>
                  <td className="trash-spacer-cell" aria-hidden="true" />
                </tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p className="trash-empty">{loading ? '正在加载回收站…' : error ? '未能显示回收站资源' : '回收站为空'}</p>}
      </section>
    </div>
  )
}
