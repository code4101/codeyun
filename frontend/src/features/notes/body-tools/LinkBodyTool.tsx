import React, { useEffect, useState } from 'react'
import { readWebArticle, type WebArticleResult } from '@/api/webOutline'
import { NoteBodyDocument } from './NoteBodyDocument'
import styles from './noteBodyTool.module.css'

const normalizedTitle = (value: string) => value.normalize('NFKC').replace(/\s+/g, '').toLocaleLowerCase()

function removeDuplicateTitle(content: string, articleTitle: string, noteTitle: string) {
  const match = content.match(/^\s*#\s+(.+?)\s*#?\s*(?:\r?\n|$)/)
  if (!match) return content
  const heading = normalizedTitle(match[1] ?? '')
  const matchingTitles = [articleTitle, noteTitle].map(normalizedTitle).filter(Boolean)
  return matchingTitles.includes(heading) ? content.slice(match[0].length).trimStart() : content
}

function readableError(error: unknown) {
  if (error && typeof error === 'object' && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    if (typeof response?.data?.detail === 'string') return response.data.detail
  }
  return error instanceof Error ? error.message : '公开网页暂时无法读取'
}

function activateExternalLink({ href, event }: { href: string; event: MouseEvent }) {
  if (!/^https?:\/\//i.test(href)) return
  event.preventDefault()
  window.open(href, '_blank', 'noopener,noreferrer')
}

export function LinkBodyTool({ url, noteTitle, onEdit }: {
  url: string
  noteTitle: string
  onEdit?: () => void
}) {
  const [request, setRequest] = useState(0)
  const [loading, setLoading] = useState(true)
  const [errorText, setErrorText] = useState('')
  const [article, setArticle] = useState<WebArticleResult | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    void readWebArticle(url, signal).then(result => {
      if (!signal.aborted) setArticle(result)
    }).catch(error => {
      if (signal.aborted) return
      setArticle(null)
      setErrorText(readableError(error))
    }).finally(() => {
      if (!signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [request, url])

  function reload() {
    setLoading(true)
    setErrorText('')
    setRequest(value => value + 1)
  }

  return <section className={styles.linkBody} aria-label="网页正文工具">
    <header className={styles.toolBar}>
      <span className={styles.toolName}>
        <svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
          <path d="M10 13a4 4 0 0 0 6 .5l4-4a4 4 0 0 0-5.7-5.7L12 6M14 11a4 4 0 0 0-6-.5l-4 4a4 4 0 0 0 5.7 5.7L12 18" />
        </svg>
        网页正文
      </span>
      <span className={styles.toolMeta}>{article?.title || (loading ? '正在读取…' : '正文未载入')}</span>
      <div className={styles.toolActions}>
        <button type="button" disabled={loading} onClick={reload}>{loading ? '读取中' : '刷新'}</button>
        <a href={url} target="_blank" rel="noopener noreferrer">原文</a>
        {onEdit && <button type="button" onClick={onEdit}>编辑</button>}
      </div>
    </header>
    {loading ? <p className={styles.toolState} role="status">正在提取公开网页正文…</p>
      : errorText ? <div className={styles.toolError} role="alert">
        <span>{errorText}</span>
        <button type="button" onClick={reload}>重试</button>
        <a href={url} target="_blank" rel="noopener noreferrer">打开原网页</a>
      </div>
      : article && <div className={styles.articleSheet}>
        {article.truncated && <p className={styles.truncationNote}>正文较长，已显示前 {article.content.length.toLocaleString()} 字。</p>}
        <NoteBodyDocument document={{
          id: article.final_url,
          title: article.title,
          content: article.format === 'markdown' ? removeDuplicateTitle(article.content, article.title, noteTitle) : article.content,
          format: article.format,
          capabilities: { canEdit: false, canAnnotate: false },
        }} onLinkActivate={activateExternalLink} />
      </div>}
    <div className={styles.sourceLine}>
      <span>来源</span>
      <a href={url} target="_blank" rel="noopener noreferrer">{url}</a>
    </div>
  </section>
}
