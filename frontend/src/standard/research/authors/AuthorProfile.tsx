import React, { useEffect, useState } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { fetchAuthor, type PaperAuthor } from '@/api/paperAuthors'
import { RouteLink } from '@/router/RouteLink'
import type { RouteNavigation } from '@/router/reactRoute'
import styles from './authors.module.css'

function externalHref(value: string | null | undefined) {
  try {
    const url = new URL(value ?? '')
    if (url.protocol === 'https:' || url.protocol === 'http:') return url.href
  } catch { /* Incomplete records can still render the rest of the profile. */ }
  return undefined
}

export function AuthorProfile({ id, navigation }: { id: string; navigation: RouteNavigation }) {
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<{ detail: PaperAuthor } | { error: string } | null>(null)
  useEffect(() => {
    if (!id) return
    const request = new AbortController()
    void fetchAuthor(id, request.signal).then(detail => {
      if (!request.signal.aborted) setResult({ detail })
    }, error => {
      if (!request.signal.aborted) setResult({ error: errorMessage(error) })
    })
    return () => request.abort()
  }, [id, attempt])

  return <article className={styles.profile} aria-label="作者详情">
    {!id ? <p className={styles.muted}>选择一位作者查看身份、论文角色与核验依据。</p>
      : !result ? <p className={styles.muted} role="status">正在读取作者详情…</p>
      : 'error' in result ? <div><p className={styles.error} role="alert">{result.error}</p>
        <button type="button" onClick={() => { setResult(null); setAttempt(previous => previous + 1) }}>重试作者详情</button></div>
      : <ProfileDetails detail={result.detail} navigation={navigation} />}
  </article>
}

function ProfileDetails({ detail, navigation }: { detail: PaperAuthor; navigation: RouteNavigation }) {
  const papers = detail.papers ?? []
  const affiliations = [...new Set(papers.map(paper => paper.affiliation_as_published).filter(Boolean))]
  const aliases = [...detail.aliases, ...detail.pinyin_variants]
  const homepage = externalHref(detail.homepage)

  return <>
    <div className={styles.profileHead}>
      <div>
        <h2>{detail.canonical_name_zh || detail.canonical_name_en}</h2>
        {detail.canonical_name_zh && <p className={styles.latin}>{detail.canonical_name_en}</p>}
      </div>
      {homepage && <a className={styles.homepage} href={homepage} target="_blank" rel="noopener noreferrer">个人主页 ↗</a>}
    </div>
    <dl className={styles.facts}>
      <div><dt>中文名状态</dt><dd>{detail.zh_name_status === 'verified' ? '已找到并核实' : '暂未找到可靠汉字署名'}</dd></div>
      <div><dt>身份可信度</dt><dd>{detail.identity_confidence}</dd></div>
      <div><dt>论文署名机构</dt><dd>{affiliations.join(' · ') || detail.affiliations.join(' · ') || '待补'}</dd></div>
      <div><dt>核验日期</dt><dd>{detail.verified_at}</dd></div>
    </dl>
    <section>
      <h3>论文与角色</h3>
      <ul className={styles.paperList}>
        {papers.map(paper => <li key={paper.paper_id}>
          <RouteLink navigation={navigation} to={`/paper-research/papers/${encodeURIComponent(paper.paper_id)}`}>{paper.title}</RouteLink>
          <span>{paper.role_label}{paper.author_order ? ` · 第 ${paper.author_order} 署名` : ''}</span>
          <small>{paper.name_as_published}{paper.affiliation_as_published ? ` · ${paper.affiliation_as_published}` : ''}</small>
        </li>)}
        {!papers.length && <li className={styles.muted}>此作者按论文族规则关联，尚未建立单篇署名记录。</li>}
      </ul>
    </section>
    {detail.affiliations.length > 0 && <section>
      <h3>机构轨迹</h3>
      <p className={styles.chips}>{detail.affiliations.map(affiliation => <span key={affiliation}>{affiliation}</span>)}</p>
    </section>}
    {aliases.length > 0 && <section>
      <h3>别名与拼音</h3>
      <p className={styles.notes}>{aliases.join(' · ')}</p>
      <small>这些字段只参与召回，不能单独确认身份。</small>
    </section>}
    <section>
      <h3>核验依据</h3>
      <ol className={styles.evidence}>{detail.evidence?.map(source => {
        const href = externalHref(source.url)
        return <li key={`${source.source_type}:${source.url}:${source.quote}`}>
          {href ? <a href={href} target="_blank" rel="noopener noreferrer">{source.title}</a> : <span>{source.title}</span>}
          <p>{source.quote}</p>
          <small>{source.source_type} · {source.checked_at}</small>
        </li>
      })}</ol>
    </section>
    {detail.notes && <section><h3>匹配备注</h3><p className={styles.notes}>{detail.notes}</p></section>}
  </>
}
