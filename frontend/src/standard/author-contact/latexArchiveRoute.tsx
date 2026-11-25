import React, { useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import api from '@/api'
import type { ReactRouteServices } from '@/router/reactRoute'
import { createResumeImageRequest } from './resumeImageRequest'
import { ResumeOriginalDialog, type ResumeImage } from './ResumeOriginalDialog'
import './latexArchive.css'

interface Version {
  id: string
  title: string
  pages: number[]
  sourceName: string | null
}

const endpoint = '/admin/author-resume/latex'

export default function LatexArchivePage({ account }: ReactRouteServices) {
  const { user, token } = useSyncExternalStore(account.subscribe, account.getSnapshot)
  return token && user?.is_superuser ? <LatexArchive key={account.getGeneration()} /> : null
}

function LatexArchive() {
  const [versions, setVersions] = useState<Version[] | null>(null)
  const [activeId, setActiveId] = useState('')
  const [failed, setFailed] = useState(false)
  const active = versions?.find(version => version.id === activeId) ?? versions?.[0]

  useEffect(() => {
    const request = new AbortController()
    void api.get<Version[]>(endpoint, { signal: request.signal }).then(({ data }) => {
      if (!request.signal.aborted) setVersions(data)
    }, () => {
      if (!request.signal.aborted) setFailed(true)
    })
    return () => request.abort()
  }, [])

  return <article className="latex-archive">
    <header className="archive-header">
      <h1>LaTeX 简历</h1>
      {Boolean(versions?.length) && <nav aria-label="简历版本">
        {versions?.map(version => <button key={version.id} type="button" aria-pressed={version.id === active?.id}
          onClick={() => setActiveId(version.id)}>{version.title}</button>)}
      </nav>}
    </header>
    {failed ? <p role="alert">简历目录加载失败，请刷新重试。</p>
      : active ? <ArchiveVersion key={active.id} version={active} />
        : <p role="status">{versions === null ? '正在加载简历…' : '暂无简历版本。'}</p>}
  </article>
}

function ArchiveVersion({ version }: { version: Version }) {
  const [previews, setPreviews] = useState<Record<number, string>>({})
  const [previewError, setPreviewError] = useState(false)
  const [sourceOpen, setSourceOpen] = useState(false)
  const [original, setOriginal] = useState<ResumeImage | null>(null)
  const basePath = `${endpoint}/${encodeURIComponent(version.id)}`

  useEffect(() => {
    const request = createResumeImageRequest()
    for (const page of version.pages) {
      void request.read(`${basePath}/pages/${page}?size=preview`).then(url => {
        if (!request.signal.aborted) setPreviews(previous => ({ ...previous, [page]: url }))
      }, () => {
        if (!request.signal.aborted) setPreviewError(true)
      })
    }
    return request.dispose
  }, [basePath, version.pages])

  return <>
    {version.sourceName ? <div className="archive-actions">
      <button className="source-button" type="button" aria-expanded={sourceOpen} aria-controls="latex-source"
        onClick={() => setSourceOpen(previous => !previous)}>{sourceOpen ? '收起源码' : '查看源码'}</button>
    </div> : <p className="source-status">这版仅找到 PDF，暂无对应源码。</p>}

    <div className={`archive-content${sourceOpen ? ' with-source' : ''}`}>
      <section className="screenshots" aria-label={`${version.title}简历截图`}>
        {previewError && <p role="alert">部分截图加载失败，请刷新重试。</p>}
        {!version.pages.length && <p role="status">暂无截图。</p>}
        {version.pages.map(page => {
          const description = `${version.title} · 第 ${page} 页`
          return <div key={page} className="preview-sheet">
            {previews[page] ? <button type="button" className="preview-button" title="查看高清原图"
              aria-label={`查看第 ${page} 页高清原图`} onClick={() => setOriginal({
                path: `${basePath}/pages/${page}`, preview: previews[page], description,
              })}>
              <img src={previews[page]} alt={description} decoding="async" />
            </button> : !previewError && <p role="status">正在加载截图…</p>}
          </div>
        })}
      </section>
      {version.sourceName && <aside hidden={!sourceOpen} id="latex-source" className="source-panel">
        <h2>{version.sourceName}</h2>
        {sourceOpen && <LatexSource path={`${basePath}/source`} />}
      </aside>}
    </div>
    {original && <ResumeOriginalDialog image={original} onClose={() => setOriginal(null)} />}
  </>
}

function LatexSource({ path }: { path: string }) {
  const [source, setSource] = useState<string | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const request = new AbortController()
    void api.get<string>(path, { responseType: 'text', signal: request.signal }).then(({ data }) => {
      if (!request.signal.aborted) setSource(data)
    }, () => {
      if (!request.signal.aborted) setFailed(true)
    })
    return () => request.abort()
  }, [path])
  const tokens = useMemo(() => tokenizeLatex(source ?? ''), [source])
  if (failed) return <p role="alert">源码加载失败，请收起后重试。</p>
  if (source === null) return <p role="status">正在加载源码…</p>
  return <pre tabIndex={0} aria-label="LaTeX 源码"><code>{tokens.map(token => (
    <span key={token.offset} className={token.kind}>{token.text}</span>
  ))}</code></pre>
}

/** Read escaped control sequences before comments. React renders every token as text. */
function tokenizeLatex(text: string) {
  const result: { text: string; offset: number; kind?: string }[] = []
  let position = 0
  for (const match of text.matchAll(/\\(?:[a-zA-Z@]+\*?|[^\r\n])|%[^\r\n]*|[{}[\]$&]/g)) {
    const index = match.index!
    if (index > position) result.push({ text: text.slice(position, index), offset: position })
    const value = match[0]
    result.push({ text: value, offset: index, kind: value[0] === '\\' ? 'command' : value[0] === '%' ? 'comment' : 'punctuation' })
    position = index + value.length
  }
  if (position < text.length) result.push({ text: text.slice(position), offset: position })
  return result
}
