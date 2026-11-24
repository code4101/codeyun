import React, { useState, type CSSProperties, type FormEvent } from 'react'

import { errorMessage } from '@/api/httpErrors'
import { importLinuxDoBook } from '@/api/linuxDoBooks'
import { extractWebOutline, type WebOutlineResult } from '@/api/webOutline'
import './webOutline.css'

type Feedback = { text: string; error?: boolean }

function isLinuxDoTopic(url: string) {
  try {
    const parsed = new URL(url)
    return ['linux.do', 'www.linux.do'].includes(parsed.hostname.toLowerCase())
      && /^\/t\/(?:topic|[^/]+)\/\d+/.test(parsed.pathname)
  } catch {
    return false
  }
}

export function WebOutlineScreen() {
  const [url, setUrl] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<WebOutlineResult | null>(null)
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const [importing, setImporting] = useState(false)

  async function extract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const target = url.trim()
    if (loading || importing) return
    if (!target) {
      setFeedback({ text: '请输入文章 URL', error: true })
      return
    }

    setLoading(true)
    setError('')
    setFeedback(null)
    setResult(null)
    try {
      setResult(await extractWebOutline(target))
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setLoading(false)
    }
  }

  async function copyMarkdown(outline: WebOutlineResult) {
    try {
      await navigator.clipboard.writeText(outline.markdown)
      setFeedback({ text: 'Markdown 目录已复制' })
    } catch {
      setFeedback({ text: '复制失败，请手动选择内容', error: true })
    }
  }

  async function createLibraryBook(outline: WebOutlineResult) {
    if (importing) return
    setImporting(true)
    setFeedback(null)
    try {
      const book = await importLinuxDoBook(outline.url || url.trim())
      setFeedback({ text: `《${book.title}》已存入图书馆` })
    } catch (cause) {
      setFeedback({ text: errorMessage(cause), error: true })
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="web-outline-page">
      <header className="page-header">
        <h1>网页目录提取</h1>
        <p>输入文章地址，提取原始标题并重建为带编号的目录。</p>
      </header>
      <form className="extract-bar" onSubmit={extract}>
        <input type="search" inputMode="url" value={url} onChange={event => setUrl(event.target.value)}
          placeholder="https://example.com/article" aria-label="文章 URL" />
        <button className="primary" type="submit" disabled={loading || importing}>
          {loading ? '正在提取…' : '提取目录'}
        </button>
      </form>
      {error && <p className="result-alert" role="alert">{error}</p>}
      {feedback && <p className={feedback.error ? 'result-alert' : 'result-status'}
        role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
      {result && <OutlineResult result={result} allowImport={isLinuxDoTopic(result.url || url)}
        importing={importing} copyMarkdown={copyMarkdown} importBook={createLibraryBook} />}
      {!result && !loading && !error && <p className="empty">提取结果会显示在这里</p>}
    </div>
  )
}

interface OutlineResultProps {
  result: WebOutlineResult
  allowImport: boolean
  importing: boolean
  copyMarkdown: (result: WebOutlineResult) => void
  importBook: (result: WebOutlineResult) => void
}

function OutlineResult({ result, allowImport, importing, copyMarkdown, importBook }: OutlineResultProps) {
  return (
    <section className="result-section">
      <div className="result-toolbar">
        <strong>{result.title}</strong>
        <div className="result-actions">
          <button type="button" onClick={() => copyMarkdown(result)}>复制 Markdown</button>
          {allowImport && <button className="primary" type="button" disabled={importing}
            onClick={() => importBook(result)}>{importing ? '正在导入…' : '存入图书馆'}</button>}
        </div>
      </div>

      <ol className="outline-list">
        {result.items.map((item, index) => (
          <li key={`${item.source_index ?? 'inferred'}-${index}`}
            className={`outline-row${index === 0 ? ' document-title' : ''}`}
            style={{ '--outline-depth': Math.max(0, item.level - 1) } as CSSProperties}>
            {item.number && <span className="outline-number">{item.number}</span>}
            <span className="outline-title">{item.title}</span>
            {item.inferred && <span className="inferred-tag">推断分组</span>}
          </li>
        ))}
      </ol>

      <details className="source-collapse">
        <summary>查看网页原始标题（{result.source_headings.length}）</summary>
        <ul className="source-list">
          {result.source_headings.map(heading => (
            <li key={heading.source_index} className="source-row">
              <code>h{heading.html_level}</code>
              <span>{heading.title}</span>
            </li>
          ))}
        </ul>
      </details>
    </section>
  )
}
