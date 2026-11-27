import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import type { AccountSession } from '@/features/account/accountSession'
import type { ReactRouteServices, RouteNavigation } from '@/router/reactRoute'
import './chatShell.css'

export default function AiChatRoute({ account, navigation }: ReactRouteServices) {
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  const { token, user, profileFailed } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  const [attempt, retry] = useState(0)
  const pendingAccount = Boolean(token && !user)
  return <main className="ai-chat-page">
    {pendingAccount ? <><header className="hero-panel"><h1>AI聊天</h1></header>{profileFailed
      ? <p role="alert">暂时无法读取当前账号。 <button type="button" onClick={() => void account.fetchUserProfile()}>重试</button></p>
      : <p role="status">正在确认当前账号…</p>}</> : <ChatWorkspace key={`${generation}:${user?.id ?? 'anonymous'}:${attempt}`}
          account={account} navigation={navigation} retry={() => retry(attempt + 1)} />}
  </main>
}

function ChatWorkspace({ account, navigation, retry }: { account: AccountSession; navigation: RouteNavigation; retry: () => void }) {
  const [Workspace, setWorkspace] = useState<typeof import('./ChatWorkspaceView')['default']>()
  const [failure, setFailure] = useState('')
  useEffect(() => {
    let current = true
    void import('./ChatWorkspaceView').then(module => {
      if (current) setWorkspace(() => module.default)
    }).catch(error => { if (current) setFailure(errorMessage(error)) })
    return () => { current = false }
  }, [])
  if (Workspace) return <Workspace account={account} navigation={navigation} />
  return <>
    <header className="hero-panel"><h1>AI聊天</h1></header>
    <div className="workspace-grid">
      <aside className="control-panel"><section className="chat-model-card">
        {failure ? <p role="alert">{failure} <button type="button" onClick={retry}>重试</button></p>
          : <p role="status">正在加载聊天…</p>}
      </section></aside>
    </div>
  </>
}
