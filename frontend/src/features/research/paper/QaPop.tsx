import React from 'react'
import { useScrollTail } from '@/components/useScrollTail'
import Markdown from '@/plugins/modules/lingnet/LingnetMarkdownContent'
import type { QuoteThread } from './paperThreads'
import './qaPop.css'

const when = (ts?: number) => ts ? new Date(ts * (ts < 1e12 ? 1000 : 1)).toLocaleString('zh-CN', {
  month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit',
}) : ''

export default function QaPop({ list, x, y, onOpen }: {
  list: QuoteThread[]; x: number; y: number; onOpen: (thread: QuoteThread) => void
}) {
  const scroll = useScrollTail('y')
  return <div className="qa-pop" ref={scroll.frame} style={{ left: x, top: y }} onClick={event => event.stopPropagation()}>
    <div className="qa-content" ref={scroll.body}>
      {list.map((thread, index) => <section key={`${thread.ai}:${thread.session}:${index}`} className="qa">
        {thread.quotes.map((quote, order) => <blockquote key={order}>{quote.text}
          {quote.source && <span className="src">{quote.source}</span>}</blockquote>)}
        {thread.question && <p className="q">{thread.question}</p>}
        {thread.reply ? <div className="a"><Markdown text={thread.reply} /></div> : <p className="none">还没有回复</p>}
        <footer><span>{[when(thread.ts), thread.title].filter(Boolean).join(' · ')}</span>
          <button type="button" onClick={() => onOpen(thread)}>在对话中打开</button></footer>
      </section>)}
    </div>
  </div>
}
