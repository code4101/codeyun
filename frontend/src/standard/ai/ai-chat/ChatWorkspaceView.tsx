import React, { useId, useLayoutEffect, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { AccountSession } from '@/features/account/accountSession'
import type { RouteNavigation } from '@/router/reactRoute'
import { ChatComposer } from './ChatComposer'
import { ModelPool } from './ModelPool'
import {
  battleWinnerLabel, createChatWorkspace, formatCompactIndex, formatDuration, formatSessionUpdateTime, formatTime,
  getAssistantMessagePendingHint, getAssistantMessageStateText, renderMessageHtml,
  type ChatWorkspaceController, type ChatWorkspaceView as View,
} from './chatWorkspaceController'
import emptyImage from './chatEmpty.svg'
import './chatWorkspace.css'

export default function ChatWorkspaceView({ account, navigation }: { account: AccountSession; navigation: RouteNavigation }) {
  const [workspace, setWorkspace] = useState<ChatWorkspaceController>()
  useLayoutEffect(() => {
    const controller = createChatWorkspace(account)
    const stop = navigation.beforeLeave?.(async () => { await controller.actions.flush(); return true })
    setWorkspace(controller)
    void controller.start()
    return () => { stop?.(); controller.dispose() }
  }, [account, navigation])
  return workspace && <ChatWorkspace workspace={workspace} navigation={navigation} />
}

function ChatWorkspace({ workspace, navigation }: { workspace: ChatWorkspaceController; navigation: RouteNavigation }) {
  const view = useSyncExternalStore(workspace.subscribe, workspace.getSnapshot)
  const viewport = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }, [view.scrollRevision])
  const battle = view.mode === 'battle'
  return <>
    <header className="hero-panel"><h1>AI聊天</h1>
      <div className="view-mode-switch" role="group" aria-label="视图模式">
        <button type="button" className="view-mode-btn" aria-pressed={!battle} onClick={() => workspace.actions.setMode('chat')}>对话</button>
        <button type="button" className="view-mode-btn" aria-pressed={battle} onClick={() => workspace.actions.setMode('battle')}>对战</button>
      </div>
    </header>
    <div className="workspace-grid">
      <aside className="control-panel"><section className="chat-model-card">
        <ModelPool configured={view.configured} selected={view.selected} available={view.available}
          add={workspace.actions.addModel} remove={workspace.actions.removeModel} reorder={workspace.actions.reorderModel}
          configure={() => navigation.push('/tools/ai-config')} />
        {view.error && <p className="chat-status-alert" role="alert">{view.error}</p>}
      </section></aside>
      <section className="chat-panel"><div className="chat-surface">
        <div ref={viewport} className="messages-viewport">
          {view.rounds.length ? <div className="conversation-workspace">
            {battle && <div className="battle-scoreboard">
              <span className="battle-scoreboard-title">对战记分</span>
              {view.score.length ? <>
                {view.score.map(entry => <span key={entry.key} className="battle-score-chip">{entry.label} · {entry.wins} 胜</span>)}
                <span className="battle-scoreboard-meta">已投票 {view.votedRounds} 轮</span>
              </> : <span className="battle-scoreboard-empty">还没有投票。每一轮里点“投给它”，这里会按模型累计胜场。</span>}
            </div>}
            <div className="conversation-round-list">
              {view.rounds.map((round, index) => <ChatRound key={round.id} round={round} index={index} battle={battle}
                selectedId={view.selectedId} winnerId={view.votes[round.id] ?? ''} workspace={workspace} />)}
            </div>
          </div> : <ChatEmpty>还没有会话内容。先选一个模型，再发一条文本或加一张图片试试。</ChatEmpty>}
        </div>
        <div><ChatComposer state={view.composer} actions={workspace.actions} /></div>
        {!battle && view.rounds.length > 0 && <ResponseDetail view={view} copy={workspace.copyText} />}
      </div></section>
    </div>
    <ChatHistory view={view} workspace={workspace} />
    {view.confirmation && <RemoveSessionDialog title={view.confirmation} resolve={workspace.resolveRemoval} />}
    {view.notices.length > 0 && createPortal(<div className="chat-workspace-notices">
      {view.notices.map(item => <div key={item.id} className="chat-workspace-notice" data-kind={item.kind} role="status">{item.text}</div>)}
    </div>, document.body)}
  </>
}

type Round = View['rounds'][number]
type Message = Round['assistantMessages'][number]

function ChatRound({ round, index, battle, selectedId, winnerId, workspace }: {
  round: Round; index: number; battle: boolean; selectedId: string; winnerId: string; workspace: ChatWorkspaceController
}) {
  const question = round.userMessage
  return <article className={`conversation-round-card${round.assistantMessages.some(message => message.id === selectedId) ? ' active' : ''}`}>
    <div className="conversation-round-topline">
      <div className="conversation-round-meta">
        <span className="conversation-round-index">第 {index + 1} 轮</span>
        {question.created_at && <span className="conversation-round-time">{formatTime(question.created_at)}</span>}
        {battle && winnerId && <span className="battle-round-verdict">胜出：{battleWinnerLabel(round, winnerId)}</span>}
      </div>
      {question.content && <CopyButton text={question.content} label="复制提问" copy={workspace.copyText} />}
    </div>
    {question.images.length > 0 && <div className="message-image-list round-image-list">
      {question.images.map(image => <figure className="message-image-card" key={image.id}>
        <img src={image.preview_url} alt={image.name || '上传图片'} /><figcaption>{image.name || '图片'}</figcaption>
      </figure>)}
    </div>}
    <div className="conversation-round-question">{question.content || (question.images.length ? '（仅发送图片）' : ' ')}</div>

    {round.assistantMessages.length === 0 ? <div className="response-node-empty">当前轮次还没有模型回复节点。</div>
      : battle ? <div className="battle-grid" style={{ '--battle-columns': String(round.assistantMessages.length) } as React.CSSProperties}>
        {round.assistantMessages.map((message, position) => {
          const winner = message.id === winnerId
          return <article key={message.id} className={messageClass('battle-column', message, winner ? 'winner' : '')}>
            <header className="battle-column-head">
              <span className="battle-column-index">{formatCompactIndex(position, round.assistantMessages.length)}</span>
              <span className="battle-column-model">{modelLabel(message)}</span>
            </header>
            <div className="battle-column-body"><MessageBody message={message} /></div>
            <footer className="battle-column-foot">
              <span className="battle-column-state">{getAssistantMessageStateText(message)}</span>
              <div className="battle-column-actions">
                <CopyButton text={message.content} copy={workspace.copyText} />
                <button className="chat-small-button chat-vote" type="button" disabled={message.pending || !message.content}
                  data-winner={winner || undefined} onClick={() => workspace.voteRound(round.id, message.id)}>
                  {winner ? '已胜出' : '投给它'}
                </button>
              </div>
            </footer>
          </article>
        })}
      </div> : <div className="response-node-list">
        {round.assistantMessages.map((message, position) => <button key={message.id} type="button"
          className={messageClass('response-node', message, message.id === selectedId ? 'active' : '')}
          onClick={() => workspace.selectAssistantMessage(message.id)}>
          <span className="response-node-index">{formatCompactIndex(position, round.assistantMessages.length)}</span>
          <div className="response-node-main">
            <span className="response-node-label">{modelLabel(message)}</span>
            <span className="response-node-state">{getAssistantMessageStateText(message)}</span>
          </div>
        </button>)}
      </div>}
  </article>
}

function ResponseDetail({ view, copy }: { view: View; copy: ChatWorkspaceController['copyText'] }) {
  const message = view.selectedMessage
  return <div className="response-detail-panel"><div className="response-detail-shell">
    {message ? <article className={messageClass('response-detail-card', message)}>
      <div className="message-topline">
        <div className="message-meta">
          <span className="message-role">AI</span>
          <span className="message-model">{modelLabel(message)}</span>
          {message.pending && <span className="message-state-tag" data-stream={message.supports_stream || undefined}>
            {getAssistantMessageStateText(message)}
          </span>}
          {view.selectedRound >= 0 && <span className="message-time">第 {view.selectedRound + 1} 轮</span>}
          {message.created_at && <span className="message-time">{formatTime(message.created_at)}</span>}
          {!!message.total_duration && <span className="message-time">{formatDuration(message.total_duration)}</span>}
        </div>
        {message.content && <CopyButton text={message.content} copy={copy} />}
      </div>
      <div className="response-detail-body">{message.content
        ? <div className="message-live-shell"><MessageBody message={message} html={view.selectedHtml} /></div>
        : <MessageBody message={message} />}</div>
    </article> : <div className="response-detail-empty"><ChatEmpty>点击上方模型节点后，在这里查看完整回复。</ChatEmpty></div>}
  </div></div>
}

function MessageBody({ message, html }: { message: Message; html?: string }) {
  if (message.content) return <div className={`message-content message-markdown${message.pending ? ' message-markdown-live' : ''}`}
    dangerouslySetInnerHTML={{ __html: html ?? renderMessageHtml(message) }} />
  if (message.pending) return <div className="message-empty-state">
    <span className="message-empty-title">{message.supports_stream ? '正在思考...' : '正在生成完整回复...'}</span>
    <span className="message-empty-caption">{getAssistantMessagePendingHint(message)}</span>
  </div>
  return <div className="message-content">该模型当前还没有可展示的正文内容。</div>
}

function modelLabel(message: Message) { return message.display_model || message.model || 'AI 回复' }

function messageClass(base: string, message: Message, state = '') {
  return [base, state, message.pending && 'pending', message.error && 'error'].filter(Boolean).join(' ')
}

function ChatEmpty({ children }: { children: ReactNode }) {
  return <div className="chat-empty-state"><img src={emptyImage} alt="" /><p>{children}</p></div>
}

function CopyButton({ text, label = '复制', copy }: { text: string; label?: string; copy: ChatWorkspaceController['copyText'] }) {
  return <button className="chat-small-button chat-text-button" type="button" disabled={!text} onClick={() => void copy(text)}>
    <svg aria-hidden="true" viewBox="0 0 1024 1024" fill="currentColor">
      <path d="M768 832a128 128 0 0 1-128 128H192A128 128 0 0 1 64 832V384a128 128 0 0 1 128-128v64a64 64 0 0 0-64 64v448a64 64 0 0 0 64 64h448a64 64 0 0 0 64-64z" />
      <path d="M384 128a64 64 0 0 0-64 64v448a64 64 0 0 0 64 64h448a64 64 0 0 0 64-64V192a64 64 0 0 0-64-64zm0-64h448a128 128 0 0 1 128 128v448a128 128 0 0 1-128 128H384a128 128 0 0 1-128-128V192A128 128 0 0 1 384 64" />
    </svg>{label}
  </button>
}

function ChatHistory({ view, workspace }: { view: View; workspace: ChatWorkspaceController }) {
  return <section className="panel-card history-panel-card"><div className="chat-history-section">
    <div className="chat-history-header"><span className="chat-history-title">历史会话</span>
      <button className="chat-small-button chat-text-button" type="button" onClick={workspace.startNewSession}>新建</button>
    </div>
    {view.history.length ? <div className="chat-history-list">
      {view.history.map(session => <article key={session.id} className={`chat-history-card${session.id === view.activeSessionId ? ' active' : ''}`}>
        <button type="button" className="chat-history-main" onClick={() => workspace.switchSession(session.id)}>
          <div className="chat-history-main-topline">
            <span className="chat-history-item-title">{session.title || '未命名会话'}</span>
            {!!session.updated_at && <span className="chat-history-item-time">{formatSessionUpdateTime(session.updated_at)}</span>}
          </div>
          <div className="chat-history-item-preview">{session.preview || '没有正文内容'}</div>
        </button>
        <button type="button" className="chat-small-button chat-text-button chat-history-delete"
          onClick={() => workspace.removeSession(session.id)}>删除</button>
      </article>)}
    </div> : <div className="chat-history-empty">暂无历史会话。发出第一条消息后会自动进入这里。</div>}
  </div></section>
}

function RemoveSessionDialog({ title, resolve }: { title: string; resolve(confirmed: boolean): void }) {
  const target = useRef<HTMLDialogElement>(null)
  const id = useId()
  useLayoutEffect(() => {
    const dialog = target.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={target} className="chat-remove-dialog" aria-labelledby={id}
    onCancel={event => { event.preventDefault(); resolve(false) }} onClick={event => {
      if (event.target === event.currentTarget) resolve(false)
    }}>
    <section>
      <header><h2 id={id}>删除历史会话</h2><button type="button" aria-label="关闭" onClick={() => resolve(false)}>×</button></header>
      <p><span aria-hidden="true">⚠</span> 将删除会话“{title}”。</p>
      <footer>
        <button type="button" autoFocus className="chat-small-button" onClick={() => resolve(false)}>取消</button>
        <button type="button" className="chat-small-button chat-confirm-button" onClick={() => resolve(true)}>删除</button>
      </footer>
    </section>
  </dialog>
}
