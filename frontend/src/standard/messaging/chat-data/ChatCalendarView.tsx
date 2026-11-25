import React, { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createNoteRepository } from '@/api/noteRepository'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import type { DockTool } from '@/components/docking/dockLayout'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import type { HtmlEditorNotice } from '@/components/rich-text/HtmlNoteEditor'
import type { NoteDetailPanelProps } from '@/features/notes/components/NoteDetailPanel'
import type { SharedNoteEditorHandle } from '@/features/notes/components/SharedNoteEditor'
import { noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DeferredNoteView } from '../../notes/center/DeferredNoteView'
import { CalendarView } from '../../notes/center/CalendarView'
import type { CalendarContext, CalendarSource } from '../../notes/center/calendarControllerTypes'
import { createNoteDetailsState } from '../../notes/center/noteDetailsState'
import styles from './chatData.module.css'

const loadDetail = () => import('@/features/notes/components/NoteDetailPanel')
  .then(({ NoteDetailPanel }) => ({ default: NoteDetailPanel }))
const tabId = 'chat-data-calendar'
const source: CalendarSource = {
  tabId,
  allowCreate: false,
  showLingnetWorkload: false,
  rules: [{
    action: 'filter',
    matcher: { kind: 'field', field: 'custom_fields.wechat_daily_source', op: 'eq', value: 'mf:v4_db_storage' },
  }],
}
const tools: DockTool[] = [{ id: 'details', title: '节点正文', icon: 'document', position: 'right' }]
const noopSubscribe = () => () => {}

export default function ChatCalendarView({ account, navigation, route }: ReactRouteServices) {
  const [dock] = useState(() => createWorkbenchDockState('codeyun.chat-data.dock', tools))
  const [details] = useState(() => {
    const { user, token } = account.getSnapshot()
    const owner = noteWorkspaceOwner(user?.id, token)
    return createNoteDetailsState({ storageKey: `codeyun.notes.details-selection.v1:${owner}` })
  })
  const [session, setSession] = useState<{ context: CalendarContext; notice: (notice: HtmlEditorNotice) => void }>()
  const [notification, setNotification] = useState<HtmlEditorNotice>()
  const [titleTarget, setTitleTarget] = useState<HTMLDivElement | null>(null)
  const [actionsTarget, setActionsTarget] = useState<HTMLDivElement | null>(null)
  const editor = useRef<SharedNoteEditorHandle>(null)
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const { noteId, source: noteActions } = useSyncExternalStore(details.subscribe, details.getSnapshot)
  const repository = session?.context.repository
  const cachedNote = useSyncExternalStore(repository?.subscribeTabData ?? noopSubscribe,
    () => noteId ? repository?.getNoteSnapshot(noteId) : undefined)

  useLayoutEffect(() => {
    const generation = account.getGeneration()
    const lifetime = new AbortController()
    const { signal } = lifetime
    let noticeTimer: number | undefined
    const notice = (value: HtmlEditorNotice) => {
      if (signal.aborted) return
      setNotification(value)
      window.clearTimeout(noticeTimer)
      noticeTimer = window.setTimeout(() => setNotification(undefined), 3000)
    }
    const repository = createNoteRepository({ onError: message => notice({ kind: 'error', message }) })
    repository.ensureVirtualTab({ id: tabId, label: '聊天数据', type: 'calendar', closable: false })
    const stopOpen = details.onOpen(exclusive => dock.open('details', exclusive))
    details.activate(tabId, false)
    const stopDetail = details.subscribe(() => {
      const selected = details.getSnapshot().noteId
      if (selected) void repository.fetchNoteDetail(selected, { silent: true })
    })
    const dispose = () => {
      if (signal.aborted) return
      editor.current?.dispose()
      lifetime.abort()
      window.clearTimeout(noticeTimer)
      stopOpen()
      stopDetail()
      repository.dispose()
    }
    const unsubscribe = account.subscribe(() => {
      if (account.getGeneration() === generation) return
      dispose()
      setSession(undefined)
    })
    setSession({ context: { account, navigation, currentPath: () => route.fullPath, repository, details, signal, notice }, notice })
    return () => { unsubscribe(); dispose() }
  }, [account, navigation, route.fullPath, dock, details])

  if (!session || !repository) return null
  return <>
    {notification && <div className={styles.notice} role={notification.kind === 'error' ? 'alert' : 'status'}>
      {notification.message}
    </div>}
    <WorkbenchDock layout={layout} request={request} tools={tools} actions={dock}
      renderTitle={() => <><div ref={setTitleTarget} className={styles.detailTitle} />
        <span className={styles.detailTitleFallback}>{cachedNote?.title || '节点正文'}</span></>}
      renderActions={() => <div ref={setActionsTarget} className={styles.detailActions} />}
      renderTool={() => noteId ? <DeferredNoteView<NoteDetailPanelProps> key={noteId} load={loadDetail}
        label="正文" stateClassName={styles.notice} viewProps={{
          noteId, account, store: repository, cachedNote, editorRef: editor,
          headerTargets: { title: titleTarget, actions: actionsTarget },
          documentHref: id => navigation.resolve(`/doc/${encodeURIComponent(id)}`),
          onUpdate: note => noteActions?.update?.(note), onCreate: note => noteActions?.create?.(note),
          onDelete: id => noteActions?.remove?.(id), notice: session.notice,
        }} /> : <p className={styles.notice}>请选择一个节点</p>}>
      <CalendarView context={session.context} source={source} active label="聊天日历" />
    </WorkbenchDock>
  </>
}
