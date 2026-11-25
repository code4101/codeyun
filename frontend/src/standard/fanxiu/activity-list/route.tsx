import React, { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import type { FanxiuActivityItem } from '@/api/fanxiu/activities'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import type { ReactRouteServices } from '@/router/reactRoute'
import { FanxiuNotePane } from '../components/FanxiuNotePane'
import { ActivityTable } from './ActivityTable'
import { newActivityRow } from './activityList'
import { useActivityWorkspace } from './useActivityWorkspace'
import './activityList.css'

type Account = ReactRouteServices['account']

function activityEditKey(user: ReturnType<Account['getSnapshot']>['user']) {
  if (!user || (user.username !== '凡修手游' && !user.is_superuser)) return null
  return `fanxiu:activity-list:${user.id ?? user.username}`
}

export default function ActivityListRoute({ account }: ReactRouteServices) {
  const { user } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  const draftKey = activityEditKey(user)
  const isCurrentAccount = useCallback(() => account.getGeneration() === generation
    && activityEditKey(account.getSnapshot().user) === draftKey, [account, draftKey, generation])

  return <ActivityWorkspace key={`${generation}:${draftKey ?? 'read'}`} draftKey={draftKey} isCurrentAccount={isCurrentAccount} />
}

function paneBounds(viewport: number) {
  const narrow = window.innerWidth < 960
  const available = Math.max(460, viewport - (narrow ? 170 : 130))
  const maxHeight = Math.max(240, available - (narrow ? 300 : 360))
  const adaptiveHeight = Math.min(maxHeight, Math.max(narrow ? 280 : 320, Math.floor(available * 0.7)))
  return { maxHeight, adaptiveHeight }
}

interface MenuPosition { id: string; x: number; y: number }

function ActivityRowMenu({ position, onClose, onDelete }: {
  position: MenuPosition
  onClose: () => void
  onDelete: (id: string) => void
}) {
  const menu = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = menu.current
    if (!element) return
    const margin = 12
    element.style.left = `${Math.min(position.x, Math.max(margin, window.innerWidth - element.offsetWidth - margin))}px`
    element.style.top = `${Math.min(position.y, Math.max(margin, window.innerHeight - element.offsetHeight - margin))}px`
    element.querySelector('button')?.focus({ preventScroll: true })
  }, [position])

  useEffect(() => {
    const dismiss = (event: PointerEvent) => {
      if (!menu.current?.contains(event.target as Node)) onClose()
    }
    const escape = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('pointerdown', dismiss)
    document.addEventListener('keydown', escape)
    window.addEventListener('resize', onClose)
    window.addEventListener('scroll', onClose, true)
    return () => {
      document.removeEventListener('pointerdown', dismiss)
      document.removeEventListener('keydown', escape)
      window.removeEventListener('resize', onClose)
      window.removeEventListener('scroll', onClose, true)
    }
  }, [onClose])

  return createPortal(<div className="activity-row-menu" ref={menu} style={{ left: position.x, top: position.y }}
    onContextMenu={event => event.preventDefault()}>
    <button type="button" onClick={() => onDelete(position.id)}>删除</button>
  </div>, document.body)
}

function ActivityWorkspace({ draftKey, isCurrentAccount }: { draftKey: string | null; isCurrentAccount: () => boolean }) {
  const canEdit = Boolean(draftKey)
  const workspace = useActivityWorkspace(draftKey, isCurrentAccount)
  const [editedId, setEditedId] = useState('')
  const [menu, setMenu] = useState<MenuPosition | null>(null)
  const closeMenu = useCallback(() => setMenu(null), [])
  const pane = useCatalogPaneHeight({
    storageKey: 'fanxiu:activity-list:split-pane-height',
    minimum: 220,
    adaptiveHeight: viewport => paneBounds(viewport).adaptiveHeight,
    maximumHeight: viewport => paneBounds(viewport).maxHeight,
  })
  const selection = workspace.selection

  function addRow() {
    const row = newActivityRow(workspace.today)
    workspace.addRow(row)
    setEditedId(row.id)
  }

  function openMenu(row: FanxiuActivityItem, event: MouseEvent<HTMLTableRowElement>) {
    event.preventDefault()
    workspace.selectRow(row)
    setMenu({ id: row.id, x: event.clientX, y: event.clientY })
  }

  function deleteRow(id: string) {
    closeMenu()
    if (editedId === id) setEditedId('')
    workspace.removeRow(id)
  }

  return <div className="activity-list-page">
    <div className="activity-list-top" style={{ height: pane.height }}>
      <div className="activity-list-main" aria-busy={workspace.loading}>
        <h1>活动列表</h1>
        <section className="activity-list-card" aria-labelledby="activity-list-heading">
          <header>
            <h2 id="activity-list-heading">活动</h2>
            {canEdit && !workspace.loading && !workspace.loadError && <button type="button" onClick={addRow}>＋ 新增条目</button>}
          </header>
          {workspace.loading && <p className="activity-list-status" role="status">正在读取活动列表…</p>}
          {workspace.loadError && <p className="activity-list-error" role="alert">{workspace.loadError}</p>}
          {workspace.saveError && <p className="activity-list-error" role="alert">{workspace.saveError}</p>}
          {!workspace.loading && !workspace.loadError && <ActivityTable rows={workspace.rows} today={workspace.today}
            canEdit={canEdit} editedId={editedId} setEditedId={setEditedId} selectedId={selection?.id}
            selectRow={row => { closeMenu(); workspace.selectRow(row) }} updateRow={workspace.updateRow} openMenu={openMenu} />}
        </section>
      </div>
      <div className="activity-list-separator" role="separator" aria-orientation="horizontal" aria-label="活动列表高度"
        tabIndex={0} {...pane.separator} />
    </div>
    <section className="activity-list-document" aria-label="活动文档" aria-busy={selection?.loading}>
      {selection?.note
        ? <FanxiuNotePane key={selection.id} className="activity-note-editor" note={selection.note}
          keepalivePath={`/api/fanxiu/activity-notes/${encodeURIComponent(selection.id)}`}
          readonly={!canEdit || selection.note.can_edit === false}
          canSave={() => workspace.canSaveNote(selection.id)}
          save={(note, patch) => workspace.saveNote(selection.id, note, patch)}
          onChange={note => workspace.onNoteChange(selection.id, note)} />
        : <div className="activity-list-document-empty">
          {selection?.error ? <p className="activity-list-error" role="alert">{selection.error}</p>
            : <p role="status">{selection?.loading ? '文档加载中…' : selection ? '当前活动暂无文档' : '点击上方活动查看文档'}</p>}
        </div>}
    </section>
    {canEdit && menu && <ActivityRowMenu position={menu} onClose={closeMenu} onDelete={deleteRow} />}
  </div>
}
