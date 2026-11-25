import React, { lazy, Suspense, useEffect, useState } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import { paperAppearance } from '@/features/research/paper/paperAppearance'
import { citeText, citeTip, paperBadges, type PaperMetrics } from '@/features/research/paper/paperBadges'
import { papersPath } from './paperDiscoveryData'
import styles from './papers.module.css'

const PaperPdf = lazy(() => import('@/features/research/paper/PaperPdf'))

interface Reference {
  n: number
  title?: string
  title_zh?: string
  authors?: string
  year?: number
  venue?: string
  abstract_zh?: string
  url?: string
  arxiv?: string
  pdf?: string
  metrics?: PaperMetrics | null
}

function localizedTitle(reference: Reference) {
  const english = (reference.title || '').trim().toLowerCase()
  return (reference.title_zh || '').replace(/[（(]([^（）()]*)[）)]\s*$/, (suffix, title: string) =>
    title.trim().toLowerCase() === english ? '' : suffix).trim()
}

export function PaperReference({ paper, number }: { paper: string; number: number }) {
  const [reference, setReference] = useState<Reference>()
  const [error, setError] = useState('')
  const base = `${papersPath}/${encodeURIComponent(paper)}`
  useEffect(() => {
    const request = new AbortController()
    void http.get<Record<string, Reference>>(`${base}/refs`, { timeout: 30_000, signal: request.signal }).then(({ data }) => {
      if (request.signal.aborted) return
      const match = Object.values(data).find(item => item.n === number)
      if (!match) { setError('没有这条参考文献'); return }
      setReference(match)
      document.title = localizedTitle(match) || match.title || document.title
    }).catch(reason => { if (!request.signal.aborted) setError(errorMessage(reason)) })
    return () => request.abort()
  }, [base, number])

  if (error) return <p role="alert">{error}</p>
  if (!reference) return <p role="status">正在加载参考文献…</p>
  const style = paperAppearance(reference.metrics, reference.venue, reference.year)
  const title = localizedTitle(reference)
  const source = reference.url && /^https?:\/\//i.test(reference.url) ? reference.url : null
  const citations = citeText(reference.metrics)
  const badges = paperBadges(reference.metrics)
  return <section className={styles.reference}>
    <header>
      <h1 style={style.style} title={style.title}>[{reference.n}] {title || reference.title}</h1>
      {title && <p>{reference.title}</p>}
      <p>{[reference.authors, reference.venue, reference.year].filter(Boolean).join(' · ')}
        {source && <> <a href={source} target="_blank" rel="noopener">{reference.arxiv ? `arXiv ${reference.arxiv}` : '出处'}</a></>}
      </p>
      {(citations || badges.length > 0) && <div className={styles.referenceBadges}>
        {citations && <span title={citeTip(reference.metrics)}>{citations}</span>}
        {badges.map(badge => <span key={badge.kind} data-kind={badge.kind} title={badge.tip}>{badge.label}</span>)}
      </div>}
      {reference.abstract_zh && <p className={styles.referenceAbstract}><strong>摘要</strong>　{reference.abstract_zh}</p>}
    </header>
    {reference.pdf ? <Suspense fallback={<p role="status">正在加载阅读器…</p>}>
      <PaperPdf paper={paper} title={reference.title || ''} src={`${base}/refs/${reference.n}.pdf`} />
    </Suspense> : <p>这篇没有可下载的 PDF{source && <>，请看<a href={source} target="_blank" rel="noopener">出处</a></>}。</p>}
  </section>
}
