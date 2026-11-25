import React, { lazy, Suspense, useLayoutEffect, useMemo, useState, useSyncExternalStore } from 'react'
import api from '@/api'
import { createReaderNotesSession, type ReadingNotePage } from './readerNotesSession'
import type { ReaderTreeItem } from './readerTree'
import './ReaderNotesPanel.css'

const Editor = lazy(() => import('@/components/rich-text/HtmlNoteEditor').then(module => ({ default: module.HtmlNoteEditor })))
type ScopeItem = Pick<ReaderTreeItem, 'id' | 'title' | 'parentId'>
const currentChapter = '@current'

function ancestry(items: ScopeItem[], chapterId: string) {
  const byId = new Map(items.map(item => [item.id, item]))
  const seen = new Set<string>(), result: ScopeItem[] = []
  for (let item = byId.get(chapterId); item && !seen.has(item.id); item = byId.get(item.parentId ?? '')) {
    result.push(item)
    seen.add(item.id)
  }
  return result
}

export default function ReaderNotesPanel({ resourceType, resourceId, bookTitle, chapterId, items, owner, active = true }: {
  resourceType: string; resourceId: string; bookTitle: string; chapterId: string; items: ScopeItem[]; owner?: number; active?: boolean
}) {
  const [session] = useState(() => createReaderNotesSession({
    read: async (scope, signal) => (await api.get<ReadingNotePage>('/library-reading-notes', { params: scope, signal })).data,
    write: async (page, signal) => (await api.put<ReadingNotePage>('/library-reading-notes', page, { signal })).data,
    storage: { getItem: key => localStorage.getItem(key), setItem: (key, value) => localStorage.setItem(key, value),
      removeItem: key => localStorage.removeItem(key) },
  }))
  const { key, content, loading, saving, dirty, error, conflict } = useSyncExternalStore(session.subscribe, session.getSnapshot)
  const scopes = useMemo(() => ancestry(items, chapterId), [items, chapterId])
  const book = JSON.stringify([owner, resourceType, resourceId])
  const [selection, setSelection] = useState({ book, scope: currentChapter })
  const valid = selection.book === book && (selection.scope === '' || selection.scope === currentChapter || scopes.some(item => item.id === selection.scope))
  const choice = valid ? selection.scope : currentChapter
  const chapter = choice === currentChapter ? chapterId : choice

  useLayoutEffect(() => {
    if (!valid) setSelection({ book, scope: currentChapter })
  }, [book, valid])
  useLayoutEffect(() => {
    void session.select(owner, active ? { resource_type: resourceType, resource_id: resourceId, chapter_id: chapter } : undefined)
  }, [session, owner, active, resourceType, resourceId, chapter])
  useLayoutEffect(() => () => session.dispose(), [session])

  const status = owner === undefined ? '登录后可保存个人笔记' : loading ? '正在读取…' : saving ? '正在保存…' : dirty ? '草稿' : ''
  return <section className="reading-notes" aria-label="阅读笔记">
    <label className="scope">绑定范围<select value={choice} onChange={event => setSelection({ book, scope: event.currentTarget.value })} aria-label="笔记绑定范围">
      <option value={currentChapter}>{chapterId ? `当前章节 · ${scopes[0]?.title || '当前目录'}` : `整本书 · ${bookTitle}`}</option>
      {scopes.slice(1).map(item => <option key={item.id} value={item.id}>上级目录 · {item.title}</option>)}
      <option value="">整本书 · {bookTitle}</option>
    </select></label>
    <div className="note-body">
      {key && !loading && <Suspense fallback={<p role="status">正在加载编辑器…</p>}>
        <Editor key={key} modelValue={content} mode="simple" autoFocusOnEmpty={false} onChange={session.edit} />
      </Suspense>}
    </div>
    <footer className="note-status-bar">
      {error ? <>
        <span className="error status-text" role="alert" title={error}>{error}</span>
        {conflict ? <button type="button" onClick={() => void session.reload()}>读取最新</button>
          : <button type="button" onClick={() => void session.retry()}>重试</button>}
      </> : <span className="status-text" role="status" aria-live="polite">{status}</span>}
    </footer>
  </section>
}
