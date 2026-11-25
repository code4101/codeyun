import React, { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import { WorkspaceCommands } from '@/components/editor-workspace/WorkspaceCommands'
import { WorkspaceTabs } from '@/components/editor-workspace/WorkspaceTabs'
import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import { NOTE_VIEW_CATALOG, noteWorkspaceOwner } from '@/features/notes/noteWorkspaceTabs'
import type { ReactRouteServices } from '@/router/reactRoute'
import { markBootPerf } from '@/utils/bootPerf'
import { DiarySettingsPanel } from './DiarySettingsPanel'
import { restoreDiarySettings, storeDiarySetting, type DiarySettings } from './diarySettings'
import type { DiaryContent, DiaryContentState } from './mountDiaryContent'
import './diaryWorkspace.css'

markBootPerf('notes-center.module')

const toolItems = [
  { id: 'tool:views', label: '打开视图' }, { id: 'tool:filters', label: '筛选' },
  { id: 'tool:details', label: '节点正文' }, { id: 'tool:node-tools', label: '节点工具' },
  { id: 'tool:diary-settings', label: '星图日记设置' },
]

export default function NotesCenter(services: ReactRouteServices) {
  const account = useSyncExternalStore(services.account.subscribe, services.account.getSnapshot)
  const owner = noteWorkspaceOwner(account.user?.id, account.token)
  return <DiaryWorkspace key={`${services.account.getGeneration()}:${owner}`} services={services} owner={owner} />
}

function DiaryWorkspace({ services, owner }: { services: ReactRouteServices; owner: string }) {
  const { account, route, navigation } = services
  const [settings, setSettings] = useState(() => restoreDiarySettings(owner))
  const [attempt, retry] = useState(0)
  const [ready, setReady] = useState(false)
  const [error, setError] = useState('')
  const [state, setState] = useState<DiaryContentState>()
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<DiaryContent | null>(null)
  const latest = useRef({ path: route.fullPath, settings })
  latest.current = { path: route.fullPath, settings }

  useLayoutEffect(() => {
    const target = host.current
    if (!target) return
    const lifetime = new AbortController()
    const { signal } = lifetime
    let content: DiaryContent | undefined
    const generation = account.getGeneration()
    const dispose = () => {
      lifetime.abort()
      content?.unmount()
      content = undefined
      mounted.current = null
    }
    const unsubscribe = account.subscribe(() => { if (account.getGeneration() !== generation) dispose() })
    setReady(false)
    setError('')
    void import('./mountDiaryContent').then(async ({ mountDiaryContent }) => {
      signal.throwIfAborted()
      const initial = latest.current
      content = await mountDiaryContent(target, account, navigation, owner, initial.path, initial.settings, signal,
        snapshot => { if (!signal.aborted) setState(snapshot) })
      if (signal.aborted) { content.unmount(); return }
      mounted.current = content
      if (latest.current.path !== initial.path) content.setLocation(latest.current.path)
      content.setSettings(latest.current.settings)
      setReady(true)
    }).catch(reason => { if (!signal.aborted) setError(errorMessage(reason)) })
    return () => { unsubscribe(); dispose() }
  }, [account, attempt, navigation, owner])

  useEffect(() => mounted.current?.setLocation(route.fullPath), [route.fullPath])

  function update<K extends keyof DiarySettings>(field: K, value: DiarySettings[K]) {
    const next = { ...latest.current.settings, [field]: value }
    latest.current.settings = next
    setSettings(next)
    storeDiarySetting(owner, field, value)
    mounted.current?.setSettings(next)
  }
  const menus: WorkspaceMenuItem[] = [
    { id: 'diary', label: '日记', children: [{ id: 'trash', label: '回收站' }] },
    { id: 'views', label: '视图', children: NOTE_VIEW_CATALOG.map(view => ({ id: `view:${view.id}`, label: view.label, disabled: !ready })) },
    { id: 'window', label: '窗口', disabled: !ready, children: [...toolItems, ...(state?.windowCommands ?? [])] },
  ]
  function select(id: string) {
    if (id === 'trash') navigation.push('/notes/trash')
    else if (id.startsWith('view:')) mounted.current?.activate(id.slice(5))
    else mounted.current?.windowCommand(id)
  }

  return <section className="notes-center" aria-label="星图日记">
    <WorkspaceCommands items={menus} select={select} />
    {error ? <p role="alert">加载日记视图失败：{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !ready && <p role="status">正在加载日记视图…</p>}
    <div ref={host} className="notes-center-content" />
    {ready && state?.tabsHost && createPortal(<WorkspaceTabs tabs={state.tabs} active={state.active} label="日记视图"
      activate={id => mounted.current?.activate(id)} close={id => mounted.current?.close(id)}
      move={(id, before) => mounted.current?.move(id, before)} />, state.tabsHost)}
    {ready && state?.launcher && createPortal(<nav className="view-launcher" aria-label="打开视图">
      {NOTE_VIEW_CATALOG.map(view => <button key={view.id} type="button"
        onClick={() => mounted.current?.activate(view.id)}>{view.label}</button>)}
    </nav>, state.launcher)}
    {ready && state?.settingsPanel && createPortal(<DiarySettingsPanel settings={settings} update={update} />, state.settingsPanel)}
  </section>
}
