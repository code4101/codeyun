import React, { memo, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { askReadingQuestion, fetchQaConversation, saveQaConversation, type QaSource, type QaTurn } from '@/api/libraryQa'
import { readerAssistantLogo } from './readerAssistantBrand'
import { renderReaderAnswer } from './readerAnswerMarkdown'
import { createReaderQaSession, type ReaderQaContext } from './readerQaSession'
import './ReaderQaPanel.css'

const suggestions = ['概括这一章', '解释关键概念', '这段话怎么理解？']

const Turn = memo(function Turn({ turn, navigate }: { turn: QaTurn; navigate: (source: QaSource) => void }) {
  const { result } = turn
  return <article className={`qa-turn ${turn.role}`} aria-label={turn.role === 'user' ? '你的问题' : '助手回答'}>
    {turn.role === 'assistant'
      ? <div className="qa-text qa-markdown" dangerouslySetInnerHTML={{ __html: renderReaderAnswer(turn.content) }} />
      : <div className="qa-text">{turn.content}</div>}
    {result && <>
      {result.context.warnings.map(warning => <p className="qa-warning" key={warning}>{warning}</p>)}
      {!!result.sources.length && <details className="qa-sources">
        <summary>参考来源 · {result.sources.length}</summary>
        <div className="qa-source-list"><span className="qa-source-context">{turn.location}</span>
          {result.sources.map(source => <button key={source.number} type="button" onClick={() => navigate(source)}>[{source.number}] {source.title}</button>)}
        </div>
      </details>}
      {!!result.web_sources?.length && <details className="qa-sources">
        <summary>网页来源 · {result.web_sources.length}</summary>
        <div className="qa-source-list">{result.web_sources.map(source => <a key={source.url} href={source.url}
          target="_blank" rel="noopener noreferrer">{source.title}</a>)}</div>
      </details>}
    </>}
  </article>
})

export default function ReaderQaPanel({ bookTitle, navigate, resourceType, resourceId, chapterId, chapterTitle, page, bookshelfId, owner }: ReaderQaContext & {
  bookTitle: string; navigate: (source: QaSource) => void
}) {
  const [session] = useState(() => createReaderQaSession({
    fetch: fetchQaConversation, save: saveQaConversation, ask: askReadingQuestion,
    storage: { getItem: key => localStorage.getItem(key), setItem: (key, value) => localStorage.setItem(key, value) },
  }))
  const { turns, question, location, busy, loading, error, historyError, historyConflict } = useSyncExternalStore(session.subscribe, session.getSnapshot)
  const messages = useRef<HTMLDivElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const previousTurns = useRef(turns)
  const disabled = busy || loading || owner === undefined

  useLayoutEffect(() => {
    void session.setContext({ resourceType, resourceId, chapterId, chapterTitle, page, bookshelfId, owner })
  }, [session, resourceType, resourceId, chapterId, chapterTitle, page, bookshelfId, owner])
  useLayoutEffect(() => () => session.dispose(), [session])
  useLayoutEffect(() => {
    if ((busy || turns.length > previousTurns.current.length) && messages.current) {
      messages.current.scrollTo({ top: messages.current.scrollHeight,
        behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
    }
    previousTurns.current = turns
  }, [turns, busy])

  return <section className="reader-qa" aria-label="阅读助手">
    <header className="qa-header">
      <div className="qa-brand"><img src={readerAssistantLogo} alt="" draggable={false} /><strong>阅读助手</strong></div>
      <button type="button" className="qa-new" title="清空已保存的对话" aria-label="清空已保存的对话"
        disabled={loading || !!historyError || owner === undefined} onClick={session.clear}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>
      </button>
    </header>
    <div className="qa-context" title={`${bookTitle} · ${location}`}>{bookTitle}<span> · {location}</span></div>
    <div ref={messages} className={`qa-messages${turns.length || busy ? '' : ' is-empty'}`} aria-live="polite">
      {!turns.length && !busy && <div className="qa-welcome">
        <div className="qa-welcome-mark"><img src={readerAssistantLogo} alt="" draggable={false} /></div>
        <h3>想聊聊这本书？</h3>
        <div className="qa-suggestions">{suggestions.map(text => <button key={text} type="button" disabled={disabled}
          onClick={() => { session.setQuestion(text); input.current?.focus() }}>{text}</button>)}</div>
      </div>}
      {turns.map((turn, index) => <Turn key={index} turn={turn} navigate={navigate} />)}
      {busy && <>
        <article className="qa-turn user" aria-label="你的问题"><div className="qa-text">{question}</div></article>
        <div className="qa-thinking" role="status" aria-label="正在回答"><i /><i /><i /></div>
      </>}
    </div>
    <div className="qa-input">
      {historyError && <div className="qa-warning" role="alert">{historyError} {!historyConflict && <button type="button" onClick={() => void session.retry()}>重试</button>}{' '}
        <button type="button" onClick={() => void session.reload()}>读取最新</button></div>}
      {error && <div className="qa-warning" role="alert">{error} <button type="button" onClick={() => void session.send(true)}>重试</button></div>}
      <div className="qa-composer">
        <textarea ref={input} value={question} rows={2} maxLength={2000} aria-label="阅读问题" placeholder="问问这本书…"
          disabled={disabled} onChange={event => session.setQuestion(event.target.value)} onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault()
              void session.send()
            }
          }} />
        <button type="button" className="qa-send" disabled={disabled || !!historyError || !question.trim()} aria-label={busy ? '正在回答' : '发送问题'}
          title={busy ? '正在回答' : '发送问题'} onClick={() => void session.send()}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 19V5m-6 6 6-6 6 6" /></svg>
        </button>
      </div>
      <p className="qa-input-hint">{owner === undefined ? '登录后可提问' : 'Enter 发送'}</p>
    </div>
  </section>
}
