import React, { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import { ChatComposer } from './ChatComposer'
import { ModelPool } from './ModelPool'
import type { AiChatViewMode, ChatWorkspaceActions, ChatWorkspaceSnapshot } from './workspaceContract'
import './chatShell.css'

export default function AiChatRoute({ account, navigation }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const { token, user, profileFailed } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [attempt, retry] = useState(0)
  const pendingAccount = Boolean(token && !user)
  return <main className="ai-chat-page">
    {pendingAccount ? <><ChatTitle />{profileFailed
      ? <p role="alert">暂时无法读取当前账号。 <button type="button" onClick={() => void account.fetchUserProfile()}>重试</button></p>
      : <p role="status">正在确认当前账号…</p>}</> : <ChatWorkspace key={`${generation}:${user?.id ?? 'anonymous'}:${attempt}`}
          account={account} navigation={navigation} retry={() => retry(attempt + 1)} />}
  </main>
}

function ChatTitle({ mode, setMode }: { mode?: AiChatViewMode; setMode?: ChatWorkspaceActions['setMode'] }) {
  return <header className="hero-panel"><h1>AI聊天</h1>
    {mode && setMode && <div className="view-mode-switch" role="group" aria-label="视图模式">
      <button type="button" className="view-mode-btn" aria-pressed={mode === 'chat'} onClick={() => setMode('chat')}>对话</button>
      <button type="button" className="view-mode-btn" aria-pressed={mode === 'battle'} onClick={() => setMode('battle')}>对战</button>
    </div>}
  </header>
}

function ChatWorkspace({ account, navigation, retry }: { account: AccountSession; navigation: RouteNavigation; retry: () => void }) {
  const host = useRef<HTMLDivElement>(null)
  const historyHost = useRef<HTMLDivElement>(null)
  const actions = useRef<ChatWorkspaceActions | null>(null)
  const [snapshot, setSnapshot] = useState<ChatWorkspaceSnapshot | null>(null)
  const [failure, setFailure] = useState('')
  useLayoutEffect(() => navigation.beforeLeave?.(async () => { await actions.current?.flush(); return true }), [navigation])

  useLayoutEffect(() => {
    if (!host.current || !historyHost.current) return
    const target = host.current
    const history = historyHost.current
    const controller = new AbortController()
    const generation = account.getGeneration()
    const stop = account.subscribe(() => { if (generation !== account.getGeneration()) controller.abort() })
    let unmount: (() => void) | undefined
    void import('./mountChatWorkspace').then(({ mountChatWorkspace }) => {
      if (controller.signal.aborted) return
      unmount = mountChatWorkspace(target, history, account, controller.signal, (view, workspaceActions) => {
        if (controller.signal.aborted) return
        actions.current = workspaceActions
        setSnapshot(view)
      })
    }).catch(error => { if (!controller.signal.aborted) setFailure(errorMessage(error)) })
    return () => { stop(); controller.abort(); unmount?.(); actions.current = null }
  }, [account])

  const workspace = actions.current
  return <>
    <ChatTitle mode={snapshot?.mode} setMode={workspace?.setMode} />
    <div className="workspace-grid">
      <aside className="control-panel"><section className="chat-model-card">
        {failure ? <p role="alert">{failure} <button type="button" onClick={retry}>重试</button></p>
          : snapshot && workspace ? <>
            <ModelPool configured={snapshot.configured} selected={snapshot.selected} available={snapshot.available}
              add={workspace.addModel} remove={workspace.removeModel} reorder={workspace.reorderModel}
              configure={() => navigation.push('/tools/ai-config')} />
            {snapshot.error && <p className="chat-status-alert" role="alert">{snapshot.error}</p>}
          </> : <p role="status">正在加载聊天…</p>}
      </section></aside>
      <div className="chat-view-host" ref={host} />
    </div>
    <div className="chat-view-host" ref={historyHost} />
    {snapshot?.composerHost && workspace && createPortal(<ChatComposer state={snapshot.composer} actions={workspace} />, snapshot.composerHost)}
  </>
}
