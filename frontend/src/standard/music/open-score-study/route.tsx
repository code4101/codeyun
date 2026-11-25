import React, { useCallback, useState, useSyncExternalStore } from 'react'
import { getOpenScoreWork, listOpenScoreWorks, type OpenScoreWork, type OpenScoreWorkSummary } from '@/api/musicTools'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import type { ReactRouteServices } from '@/router/reactRoute'
import { ScoreStudy } from './ScoreStudy'
import { sources } from './scoreModel'
import './scoreStudy.css'

const emptyWorks: OpenScoreWorkSummary[] = []
const kindOf = (work: OpenScoreWorkSummary) => work.study_kind || '完整曲目'

export default function OpenScoreStudy({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <ScoreCatalog key={account.getGeneration()} />
}

function ScoreCatalog() {
  const catalog = useCatalogResource(listOpenScoreWorks)
  const [selection, setSelection] = useState('')
  const [category, setCategory] = useState('全部')
  const [cache] = useState(() => new Map<string, OpenScoreWork>())
  const works = catalog.data?.works ?? emptyWorks
  const summaries = category === '全部' ? works : works.filter(work => kindOf(work) === category)
  const selected = works.find(work => work.id === selection) ?? works[0]
  const id = selected?.id ?? ''
  const kinds = ['全部', ...new Set(works.map(kindOf))]
  const loadWork = useCallback(async (signal: AbortSignal) => {
    const cached = cache.get(id)
    if (cached) return cached
    const work = await getOpenScoreWork(id, signal)
    if (!signal.aborted) cache.set(id, work)
    return work
  }, [id, cache])
  const detail = useCatalogResource(id ? loadWork : null)

  return <main className="open-score-page" aria-labelledby="score-page-title">
    <header className="page-head">
      <h1 id="score-page-title">内置曲库分轨试听</h1>
      <div className="head-actions">
        <div className="study-mode-links"><span>总谱 MIDI</span><a href="/tools/music-tools?ui=1&mode=multitrack">真实录音分轨</a></div>
        <div className="source-strip">{sources.map(source => <a key={source.name} href={source.url} target="_blank" rel="noreferrer">{source.name}</a>)}</div>
      </div>
    </header>
    <div className="study-layout">
      <aside className="path-pane" aria-label="内置曲库">
        <div className="pane-title">内置曲库</div>
        <div className="kind-filter" role="group" aria-label="曲目分类">{kinds.map(kind => <button key={kind} type="button"
          className={category === kind ? 'active' : ''} aria-pressed={category === kind} onClick={() => setCategory(kind)}>{kind}</button>)}</div>
        <CatalogViewport className="work-list" label="曲目列表">
          <div>{summaries.map(work => <button key={work.id} type="button" className={`work-item${id === work.id ? ' active' : ''}`}
            aria-pressed={id === work.id} onClick={() => setSelection(work.id)}>
            <span className="work-level">{work.level}</span><span className="work-name">{work.title}</span>
            <span className="work-meta">{kindOf(work)} · {work.form} · {work.part_count || work.instrumentation.length} 乐器/声部</span>
          </button>)}</div>
        </CatalogViewport>
      </aside>
      <CatalogViewport className="score-workbench" label="总谱试听与赏析">
        {selected && <WorkSummary work={detail.data ?? selected} />}
        {catalog.loading && <p className="status-panel" role="status">正在读取曲库…</p>}
        {catalog.error && <LoadError text="曲库列表加载失败。" retry={catalog.retry} />}
        {catalog.data && works.length === 0 && <p className="status-panel" role="status">曲库暂无可用曲目。</p>}
        {detail.loading && <p className="status-panel" role="status">正在下载并解析 MIDI…</p>}
        {detail.error && <LoadError text="曲目 MIDI 下载或解析失败。" retry={detail.retry} />}
        {detail.data && <ScoreStudy key={detail.data.id} work={detail.data} />}
      </CatalogViewport>
    </div>
  </main>
}

function LoadError({ text, retry }: { text: string; retry: () => void }) {
  return <div className="status-panel error" role="alert">{text} <button type="button" onClick={retry}>重试</button></div>
}

function WorkSummary({ work }: { work: OpenScoreWorkSummary }) {
  return <section className="work-summary">
    <div className="summary-main"><div className="summary-kicker">{work.level} · {work.form}</div>
      <h2>{work.title}</h2><p>{work.description}</p></div>
    <div className="summary-actions">
      {work.source_url && <a href={work.source_url} target="_blank" rel="noreferrer">谱源</a>}
      {work.pdf_url && <a href={work.pdf_url} target="_blank" rel="noreferrer">总谱 PDF</a>}
    </div>
  </section>
}
