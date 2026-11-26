import React, { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type FormEvent } from 'react'
import type { DockTool } from '@/components/docking/dockLayout'
import { WorkbenchDock } from '@/components/docking/WorkbenchDock'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import { EditorTabsView, type EditorTab } from '@/components/editor-workspace/EditorTabsView'
import { WorkspaceMenuView } from '@/components/editor-workspace/WorkspaceMenuView'
import { dockWindowLayoutItems, executeDockWindowCommand } from '@/components/editor-workspace/workspaceMenu'
import { ResourceExplorerView } from '@/components/resource-explorer/ResourceExplorerView'
import type { ResourceNode } from '@/components/resource-explorer/resourceTree'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { DesktopConversation, DesktopExecution } from './DesktopConversation'
import { workbenchProjects } from './desktopWorkbenchModel'
import { useDesktopWorkbench } from './useDesktopWorkbench'
import '@/features/reader/readerTheme.css'
import './desktopWorkbench.css'

const tools: readonly DockTool[] = [
  { id: 'chats', title: '项目与聊天', icon: 'library', position: 'left', open: true },
  { id: 'execution', title: '执行详情', icon: 'document', position: 'right' },
]

export default function CodexWorkbenchRoute(services: ReactRouteServices) {
  const { account } = services
  const generation = useSyncExternalStore(account.subscribe, account.getGeneration)
  return <CodexWorkbench key={generation} {...services} />
}

function CodexWorkbench({ account, route, navigation }: ReactRouteServices) {
  const selected = typeof route.query.thread === 'string' ? route.query.thread : ''
  const desktop = useDesktopWorkbench(account, selected)
  const current = desktop.details.get(selected)
  const [dock] = useState(() => createWorkbenchDockState('codeyun.codex.workbench.dock.v1', tools))
  const { layout, request } = useSyncExternalStore(dock.subscribe, dock.getSnapshot)
  const [tabs, setTabs] = useState<EditorTab[]>([])
  const [projectId, setProjectId] = useState('')
  const [drafts, setDrafts] = useState(new Map<string, string>())
  const [feedback, setFeedback] = useState<{ key: string; error?: string; notice?: string }>()
  const [search, setSearch] = useState('')
  const [collapsed, setCollapsed] = useState(new Set<string>())
  const [showProcess, setShowProcess] = useState(true)
  const draftKey = selected ? `thread:${selected}` : `new:${projectId}`
  const latestDraftKey = useRef(draftKey)
  latestDraftKey.current = draftKey
  const draft = drafts.get(draftKey) || ''
  const group = useMemo(() => workbenchProjects(desktop.chats, desktop.projects, search, collapsed), [desktop.chats, desktop.projects, search, collapsed])
  const running = useMemo(() => new Set(desktop.chats.filter(chat => chat.status === 'active').map(chat => chat.id)), [desktop.chats])
  const title = desktop.chats.find(chat => chat.id === selected)?.title ?? current?.thread.title
  const feed = useRef<HTMLDivElement>(null)
  const composer = useRef<HTMLTextAreaElement>(null)
  const focusComposer = useRef(false)
  const followLatest = useRef(true)

  useEffect(() => {
    if (!selected || !title) return
    setTabs(opened => {
      const tab = opened.find(chat => chat.id === selected)
      if (tab) return tab.title === title ? opened : opened.map(chat => chat.id === selected ? { id: selected, title } : chat)
      return [...opened, { id: selected, title }]
    })
  }, [selected, title])

  function open(id: string) {
    if (id === selected) { void desktop.read(id); return }
    const query = { ...route.query }
    if (id) query.thread = id
    else delete query.thread
    followLatest.current = true
    latestDraftKey.current = id ? `thread:${id}` : `new:${projectId}`
    setFeedback(undefined)
    navigation.replace(compatibilityHref({ path: route.path, query, hash: route.hash }))
  }

  function newChat(nextProject = '') {
    setProjectId(nextProject)
    open('')
    latestDraftKey.current = `new:${nextProject}`
    setFeedback(undefined)
    if (selected) focusComposer.current = true
    else composer.current?.focus()
  }

  function close(id: string) {
    const next = tabs.filter(chat => chat.id !== id)
    setTabs(next)
    if (selected !== id) return
    const remaining = next[next.length - 1]
    if (remaining) open(remaining.id)
    else newChat()
  }

  function move(id: string, before: string) {
    if (id === before) return
    setTabs(opened => {
      const tab = opened.find(chat => chat.id === id)
      const rest = opened.filter(chat => chat.id !== id)
      const index = rest.findIndex(chat => chat.id === before)
      if (!tab || index === -1) return opened
      return [...rest.slice(0, index), tab, ...rest.slice(index)]
    })
  }

  function toggle(nodes: ResourceNode[], expanded: boolean) {
    setCollapsed(previous => {
      const next = new Set(previous)
      for (const node of nodes) {
        if (expanded) next.delete(node.id)
        else next.add(node.id)
      }
      return next
    })
  }

  function command(name: string) {
    if (executeDockWindowCommand(dock, name)) return
    if (name === 'new') newChat()
    if (name === 'refresh') void desktop.refresh()
    if (name === 'history') navigation.push('/cluster/codex')
  }

  useLayoutEffect(() => {
    if (!selected && focusComposer.current && composer.current) {
      composer.current.focus()
      focusComposer.current = false
    }
  }, [selected])
  useLayoutEffect(() => {
    if (followLatest.current && feed.current) feed.current.scrollTop = feed.current.scrollHeight
  }, [selected, current])

  function older() {
    const cursor = current?.page?.nextCursor
    if (!cursor || desktop.loading) return
    followLatest.current = false
    void desktop.read(selected, cursor)
  }

  function setDraft(value: string) { setDrafts(previous => new Map(previous).set(draftKey, value)) }

  async function send() {
    const result = await desktop.submit(selected, projectId, draft.trim())
    if (!result) return
    if (result.error) {
      setFeedback({ key: draftKey, error: result.error })
      return
    }
    setDrafts(previous => {
      if (previous.get(draftKey) !== draft) return previous
      const next = new Map(previous)
      next.delete(draftKey)
      return next
    })
    if (!selected && result.created && latestDraftKey.current === draftKey) {
      open(result.created)
      setFeedback({ key: `thread:${result.created}`, notice: '已提交至 Codex 桌面' })
    } else {
      setFeedback({ key: draftKey, notice: selected || result.created ? '已提交至 Codex 桌面' : '桌面已接收新聊天，请在左侧选择查看' })
    }
    void desktop.refresh()
  }

  const error = (feedback?.key === draftKey ? feedback.error : '') || desktop.readError
  const notice = feedback?.key === draftKey ? feedback.notice : ''
  const project = desktop.projects.find(project => project.projectId === projectId)
  const projectLabel = current?.thread.cwd?.split(/[\\/]/).pop() || project?.label || 'codeyun'
  const connected = desktop.connected

  const chatList = <>
    <div className="navigation">
      <button type="button" className="new-chat" onClick={() => newChat()}>＋ 新建聊天</button>
      <input aria-label="搜索聊天" value={search} placeholder="搜索项目与聊天…" onChange={event => setSearch(event.target.value)} />
      {!desktop.chats.length && !desktop.refreshing && <p className="muted">{desktop.error ? '桌面连接不可用' : '暂无本机聊天'}</p>}
    </div>
    <ResourceExplorerView nodes={group.nodes} selectedId={selected} compactFolders={false} label="项目与聊天"
      onOpen={node => open(node.id)} onToggle={toggle} renderFileIcon={() => null}
      renderLabel={row => <><span>{row.label}</span>{running.has(row.id) && <i className="running" aria-label="运行中" />}</>}
      renderActions={({ node }) => {
        const projectId = group.projectIds.get(node.id)
        if (!projectId) return null
        const label = `在 ${node.name} 中新建会话`
        return <button type="button" className="project-new" aria-label={label} title={label}
          onClick={event => { event.stopPropagation(); newChat(projectId) }}
          onKeyDown={event => event.stopPropagation()}>＋</button>
      }} />
  </>

  return <div className={`codex-workbench library-reader-theme-dialog is-reader-theme-dark${route.query.ui === '1' ? ' standalone' : ''}`}>
    <header className="brand">
      <div><strong>Codex</strong><span>CodeYun 工作台</span></div>
      <div className="connection">
        <button type="button" onClick={() => navigation.push('/cluster/window-control')}>窗口远控</button>
        <i className={connected ? undefined : 'offline'} aria-hidden="true" />
        {connected ? '本机桌面' : desktop.refreshing ? '正在连接' : '桌面未连接'}
        <button type="button" disabled={desktop.refreshing} onClick={() => void desktop.refresh()}>{desktop.refreshing ? '同步中…' : '刷新'}</button>
      </div>
    </header>
    <div className="codex-workbench-frame">
      <WorkspaceMenuView items={[
        { id: 'chat', label: '聊天', children: [
          { id: 'new', label: '新建 CodeYun 聊天' },
          { id: 'refresh', label: '刷新会话' },
          { id: 'history', label: '历史与工时' },
        ] },
        { id: 'window', label: '窗口', children: dockWindowLayoutItems(layout) },
      ]} onSelect={command} />
      <WorkbenchDock layout={layout} tools={tools} actions={dock} request={request}
        renderTitle={() => null} renderActions={() => null}
        renderTool={id => id === 'execution'
          ? <DesktopExecution current={current} showProcess={showProcess} setShowProcess={setShowProcess} />
          : chatList}>
        <div className="editor-tab-strip">
          <EditorTabsView tabs={tabs} active={selected} evict={close} label="打开的聊天"
            onActivate={open} onClose={close} onMove={move} />
          <button type="button" className="tab-new" aria-label="新建聊天" onClick={() => newChat()}>＋</button>
        </div>
        <div className="codex-workbench-conversation">
          {current && <div className="chat-heading">
            <span>{current.thread.title}</span><button type="button" aria-label="查看执行详情" onClick={() => dock.toggle('execution')}>⋯</button>
          </div>}
          <div ref={feed} className="feed" aria-busy={desktop.loading} onScroll={event => {
            const { scrollHeight, scrollTop, clientHeight } = event.currentTarget
            followLatest.current = scrollHeight - scrollTop - clientHeight < 80
          }}>
            {!connected && desktop.error ? <ConnectionError message={desktop.error} refreshing={desktop.refreshing} retry={() => void desktop.refresh()} />
              : selected ? <DesktopConversation current={current} loading={desktop.loading} showProcess={showProcess} older={older} />
                : <Welcome setDraft={setDraft} />}
          </div>
          <div className="composer-area">
            {error && connected && <p className="alert" role="alert">{error}</p>}
            {notice && <p className="notice" role="status">{notice}</p>}
            <form className="composer" onSubmit={(event: FormEvent) => { event.preventDefault(); void send() }}>
              <div className="composer-context"><span>▱ {projectLabel}</span><span>本机 Codex 桌面</span></div>
              <textarea ref={composer} value={draft} onChange={event => setDraft(event.target.value)}
                aria-label={selected ? '继续聊天' : '新聊天消息'} placeholder={selected ? '继续这段聊天…' : '描述你想完成的工作…'}
                onKeyDown={event => {
                  if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
                  event.preventDefault()
                  void send()
                }} />
              <div className="composer-footer">
                <span>{!connected ? '等待桌面连接，草稿会保留' : selected ? '与桌面共同操作同一会话' : '新聊天将在 Codex 桌面创建'}</span>
                <button type="submit" disabled={desktop.sending || !desktop.canSend || !draft.trim()}>{desktop.sending ? '提交中…' : '发送 ↑'}</button>
              </div>
            </form>
            <footer>
              <label><input type="checkbox" checked={desktop.autoSync} onChange={event => desktop.setAutoSync(event.target.checked)} /> 自动同步</label>
              <span>{desktop.syncedAt ? `更新于 ${desktop.syncedAt}` : '等待连接'}</span><span>Enter 发送 · Shift+Enter 换行</span>
            </footer>
          </div>
        </div>
      </WorkbenchDock>
    </div>
  </div>
}

function ConnectionError({ message, refreshing, retry }: { message: string; refreshing: boolean; retry: () => void }) {
  return <div className="connection-error" role="alert">
    <h2>暂时无法连接 Codex 桌面</h2>
    <p>请确认桌面应用已打开。桌面重启后，需要在当前桌面聊天中重新绑定连接。</p>
    <button type="button" disabled={refreshing} onClick={retry}>{refreshing ? '正在重试…' : '重新连接'}</button>
    <details><summary>连接诊断</summary><p>{message}</p><code>uv run python scripts/codex_desktop.py bind</code></details>
  </div>
}

function Welcome({ setDraft }: { setDraft: (value: string) => void }) {
  return <div className="welcome">
    <div className="welcome-icon" aria-hidden="true">⌘</div>
    <h1>想在 CodeYun 中做些什么？</h1>
    <p>连接本机 Codex，在浏览器里继续工作。</p>
    <div className="suggestions">
      <button type="button" onClick={() => setDraft('分析当前工作区的变更，概括主要改动和风险。')}>分析工作区变更</button>
      <button type="button" onClick={() => setDraft('帮我定位一个问题。我会提供复现步骤。')}>排查问题</button>
    </div>
  </div>
}
