import React, { useEffect, useRef, useState } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import { useScrollTail } from '@/components/useScrollTail'
import Markdown from '@/components/rich-text/LingnetMarkdownContent'
import '@/lib/lingnet/chat/markdown.css'
import './paperKnowledgeScroll.css'
import './paperTenQuestions.css'

interface Question { id: string; number: number; question: string; answer: string; evidence: string[] }
interface Analysis {
  template: { groups: Array<{ id: string; title: string; questions: string[] }> }
  available: boolean
  basis: string[]
  questions: Question[]
}

export default function PaperTenQuestions({ paper }: { paper: string }) {
  return <Questions key={paper} paper={paper} />
}

function Questions({ paper }: { paper: string }) {
  const [data, setData] = useState<Analysis>()
  const [loadError, setLoadError] = useState('')
  const [actionError, setActionError] = useState('')
  const [regenerating, setRegenerating] = useState(false)
  const lifetime = useRef<AbortController>(undefined)
  const mutation = useRef(false)
  const scroll = useScrollTail('y')
  const endpoint = `/paper-research/papers/${encodeURIComponent(paper)}/analysis`

  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    void http.get<Analysis>(endpoint, { timeout: 30_000, signal: controller.signal }).then(({ data }) => {
      if (!controller.signal.aborted) setData(data)
    }).catch(cause => { if (!controller.signal.aborted) setLoadError(errorMessage(cause)) })
    return () => controller.abort()
  }, [endpoint])

  async function regenerate() {
    const signal = lifetime.current?.signal
    if (mutation.current || !signal || signal.aborted) return
    mutation.current = true
    setRegenerating(true)
    setActionError('')
    try {
      const { data } = await http.post<Analysis>(endpoint, {}, { timeout: 300_000, signal })
      if (!signal.aborted) setData(data)
    } catch (cause) {
      if (!signal.aborted) setActionError(errorMessage(cause))
    } finally {
      mutation.current = false
      if (!signal.aborted) setRegenerating(false)
    }
  }

  const answered = data?.questions.filter(item => item.answer).length ?? 0
  const byId = new Map(data?.questions.map(item => [item.id, item]))
  return <div className="paper-knowledge-scroll questions-scroll" ref={scroll.frame}>
    <div ref={scroll.body}><section className="ten-questions" aria-label="论文十问">
      {data && <header>
        {!data.available && <span className="status">{answered ? `${answered} / 10` : '尚未分析'}</span>}
        <button type="button" className="regenerate" disabled={regenerating} title="结合论文原文和当前高亮重新生成"
          onClick={() => void regenerate()}>{regenerating ? '正在生成…' : '重新生成'}</button>
      </header>}
      {loadError ? <p className="message error" role="alert">加载失败：{loadError}</p> : !data ? <p className="message" role="status">正在读取论文分析…</p> : <>
        {regenerating ? <p className="notice generating" role="status">正在结合论文原文和当前高亮重新梳理，通常需要一到三分钟。</p>
          : actionError && <p className="notice error" role="alert">重新生成失败：{actionError}。当前内容已保留。</p>}
        {data.template.groups.map(group => <section key={group.id} className="question-group">
          <h3>{group.title}</h3>
          {group.questions.map(id => byId.get(id)).filter((item): item is Question => Boolean(item)).map(item =>
            <article key={item.id} className="question"><h4><span>{item.number}</span>{item.question}</h4>
              {item.answer ? <div className="answer"><Markdown text={item.answer} /></div> : <p className="empty">这篇论文还没有填写此问。</p>}
              {item.evidence.length > 0 && <p className="evidence">依据：{item.evidence.join(' · ')}</p>}
            </article>)}
        </section>)}
        {data.basis.length > 0 && <footer>分析依据：{data.basis.join(' · ')}</footer>}
      </>}
    </section></div>
  </div>
}
