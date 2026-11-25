import React, { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { NoteDocAccessDialog } from '@/features/notes/components/NoteDocAccessDialog'
import { resolveUiPresentation } from '@/router/uiPresentation'
import type { ReactRouteServices } from '@/router/reactRoute'
import { DocumentGraphLinks } from './DocumentGraphLinks'
import { GraphMenu } from './GraphMenu'
import { GraphShareDialog } from './GraphShareDialog'
import { sessionUserId } from './sessionIdentity'
import type { GraphWorkspaceChrome, GraphWorkspaceHandle } from './workspaceChrome'

export default function ProjectGraphRoute(services: ReactRouteServices) {
  const { account } = services
  const profile = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const owner = profile.token && (profile.user?.id ?? sessionUserId(profile.token))
  if (owner) return <GraphRouteWorkspace key={`${generation}:${owner}`} {...services} />
  if (profile.profileFailed) return <p role="alert">连不上服务器。 <button type="button" onClick={() => void account.fetchUserProfile()}>立即重试</button></p>
  return profile.token ? <p role="status">正在加载账号信息…</p> : null
}

function GraphRouteWorkspace({ account, route, navigation }: ReactRouteServices) {
  const host = useRef<HTMLDivElement>(null)
  const mounted = useRef<GraphWorkspaceHandle | null>(null)
  const path = useRef(route.fullPath)
  path.current = route.fullPath
  const [chrome, setChrome] = useState<GraphWorkspaceChrome | null>(null)
  const [error, setError] = useState('')
  const [attempt, retry] = useState(0)
  const showMenu = resolveUiPresentation(route.query, { supportsContentOnly: true }).showWorkbench

  useLayoutEffect(() => {
    const root = host.current
    if (!root) return
    const lifetime = new AbortController()
    const generation = account.getGeneration()
    const dispose = () => { lifetime.abort(); mounted.current?.unmount(); mounted.current = null }
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) dispose() })
    setError('')
    setChrome(null)
    void import('./mountGraphWorkspace').then(async ({ mountGraphWorkspace }) => {
      lifetime.signal.throwIfAborted()
      const workspace = await mountGraphWorkspace(root, account, navigation, path.current, lifetime.signal,
        state => { if (!lifetime.signal.aborted) setChrome(state) })
      if (lifetime.signal.aborted) { workspace.unmount(); return }
      mounted.current = workspace
      await workspace.setLocation(path.current)
    }).catch(reason => { if (!lifetime.signal.aborted) setError(String(reason)) })
    return () => { stop(); dispose() }
  }, [account, navigation, attempt])

  useLayoutEffect(() => {
    void mounted.current?.setLocation(route.fullPath).catch(reason => setError(String(reason)))
  }, [route.fullPath])
  useLayoutEffect(() => navigation.beforeLeave?.(async next => await mounted.current?.prepareNavigation(next) ?? true), [navigation])

  return <div className="graph-route-host" data-graph-react-route>
    {error ? <p role="alert">图文件工作区加载失败：{error} <button type="button" onClick={() => retry(value => value + 1)}>重试</button></p>
      : !chrome && <p role="status">正在加载图文件工作区…</p>}
    <div ref={host} className="graph-route-host" />
    {showMenu && chrome?.menuHost && createPortal(<GraphMenu {...chrome} />, chrome.menuHost)}
    {chrome?.sharing && <GraphShareDialog key={chrome.sharing.documentId} {...chrome.sharing} />}
    {chrome?.documentSharing && <NoteDocAccessDialog key={chrome.documentSharing.noteRef} account={account}
      noteRef={chrome.documentSharing.noteRef} title={`#${chrome.documentSharing.noteRef}`}
      onClose={chrome.documentSharing.onClose} onSaved={chrome.documentSharing.onSaved}>
      <DocumentGraphLinks graphs={chrome.documentSharing.graphs} />
    </NoteDocAccessDialog>}
  </div>
}
