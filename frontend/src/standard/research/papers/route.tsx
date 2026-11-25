import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { errorMessage, http } from '@/api/httpErrors'
import type { PaperMeta } from '@/features/research/paper/PaperHead.vue'
import { RouteLink } from '@/router/RouteLink'
import type { ReactRouteServices } from '@/router/reactRoute'
import { PaperDiscovery } from './PaperDiscovery'
import { papersPath } from './paperDiscoveryData'
import { PaperReadingHost } from './PaperReadingHost'
import { PaperReference } from './PaperReference'
import styles from './papers.module.css'

export interface PaperDetail {
  id: string
  has_pdf: boolean
  has_html: boolean
  meta: PaperMeta | null
  collection: { id: string; name: string }
}

type DetailResult = { paper: PaperDetail } | { error: string }

export default function ResearchPapers(services: ReactRouteServices) {
  const { account, route, navigation } = services
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  const paper = typeof route.params.paper === 'string' ? route.params.paper : ''
  const collection = Array.isArray(route.query.c) ? route.query.c[0] : route.query.c

  return paper
    ? <PaperReading key={JSON.stringify([generation, paper])} id={paper} services={services} />
    : <main className={styles.papers}>
        <PaperDiscovery key={JSON.stringify([generation, collection])}
          account={account} navigation={navigation} collectionId={collection ?? ''} />
      </main>
}

function PaperReading({ id, services }: { id: string; services: ReactRouteServices }) {
  const [result, setResult] = useState<DetailResult>()
  const { account, route, navigation } = services
  const reference = route.params.sub === 'ref' ? Number(route.params.n ?? 0) : null

  useEffect(() => {
    const request = new AbortController()
    const generation = account.getGeneration()
    const current = () => !request.signal.aborted && account.getGeneration() === generation
    void http.get<PaperDetail>(`${papersPath}/${encodeURIComponent(id)}`, {
      timeout: 30_000, signal: request.signal,
    }).then(
      ({ data }) => { if (current()) setResult({ paper: data }) },
      error => { if (current()) setResult({ error: errorMessage(error) }) },
    )
    return () => request.abort()
  }, [account, id])

  if (!result) return <main className={styles.papers}><p role="status">正在加载论文…</p></main>
  if ('error' in result) return <main className={styles.papers}><p role="alert">加载失败：{result.error}</p></main>

  const { paper } = result
  const isReference = reference !== null
  const canRead = isReference || paper.has_pdf
  return <main className={`${styles.papers} ${canRead && !isReference ? styles.fill : ''}`}>
    {isReference && <p className={styles.back}>
      <RouteLink navigation={navigation} to={`${papersPath}/${encodeURIComponent(paper.id)}`}>← 返回论文</RouteLink>
    </p>}
    {isReference ? <PaperReference key={reference} paper={paper.id} number={reference} /> : canRead
      ? <PaperReadingHost paper={paper} services={services} />
      : <p>这篇论文尚无本地 PDF。</p>}
  </main>
}
