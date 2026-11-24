import React, { useEffect, useState, useSyncExternalStore } from 'react'
import { errorMessage } from '@/api/httpErrors'
import { searchAuthors, type PaperAuthor } from '@/api/paperAuthors'
import { RouteLink } from '@/router/RouteLink'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { AuthorProfile } from './AuthorProfile'
import styles from './authors.module.css'

const base = '/paper-research/authors'
const filters = { all: '全部', verified: '已核实中文名', pending: '待补中文名' }
type AuthorFilter = keyof typeof filters
type SearchResult = { query: string; attempt: number; items: PaperAuthor[]; error?: string }

function isVerified(author: PaperAuthor) { return author.zh_name_status === 'verified' }

function searchValue(value: ReactRouteServices['route']['query']['q']) {
  return (Array.isArray(value) ? value[0] : value) ?? ''
}

export default function ResearchAuthors(services: ReactRouteServices) {
  const { account } = services
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  return <AuthorDirectory key={account.getGeneration()} {...services} />
}

function AuthorDirectory({ route, navigation }: ReactRouteServices) {
  const query = searchValue(route.query.q)
  const selected = typeof route.params.author === 'string' ? route.params.author : ''
  const [filter, setFilter] = useState<AuthorFilter>('all')
  const [attempt, setAttempt] = useState(0)
  const [result, setResult] = useState<SearchResult | null>(null)

  useEffect(() => {
    const request = new AbortController()
    void searchAuthors(query.trim(), request.signal).then(items => {
      if (!request.signal.aborted) setResult({ query, attempt, items })
    }, error => {
      if (!request.signal.aborted) setResult({ query, attempt, items: [], error: errorMessage(error) })
    })
    return () => request.abort()
  }, [query, attempt])

  const current = result && result.query === query && result.attempt === attempt ? result : null
  const items = current?.items ?? []
  const visible = filter === 'all' ? items : items.filter(author => isVerified(author) === (filter === 'verified'))
  const preferred = (filter === 'all' ? visible.find(author => !isVerified(author)) : undefined) ?? visible[0]

  function authorHref(id: string) {
    return compatibilityHref({ path: `${base}/${encodeURIComponent(id)}`, query: route.query, hash: route.hash })
  }

  const defaultHref = !selected && preferred ? authorHref(preferred.id) : ''
  useEffect(() => {
    if (defaultHref) navigation.replace(defaultHref)
  }, [defaultHref, navigation])

  function submitSearch(value: string) {
    const next = { ...route.query }
    if (value) next.q = value
    else delete next.q
    if (value === query.trim()) setAttempt(previous => previous + 1)
    navigation.replace(compatibilityHref({ path: base, query: next, hash: route.hash }))
  }

  function applyFilter(value: AuthorFilter) {
    setFilter(value)
    const first = value === 'all' ? items[0] : items.find(author => isVerified(author) === (value === 'verified'))
    if (first && first.id !== selected) navigation.push(authorHref(first.id))
  }

  const verified = items.filter(isVerified).length
  const counts = { all: items.length, verified, pending: items.length - verified }
  return <section className={styles.authors} aria-labelledby="paper-author-title">
    <header className={styles.hero}>
      <div>
        <h1 id="paper-author-title">作者库</h1>
        <p className={styles.intro}>按中英文名、拼音、机构与论文检索。中文名根据主页、机构、论文、合作者或外部 ID 核实。</p>
      </div>
      <RouteLink className={styles.back} navigation={navigation} to="/paper-research/papers">论文库</RouteLink>
    </header>
    <div className={styles.workspace}>
      <aside className={styles.directory} aria-label="作者列表">
        <AuthorSearch key={query} initial={query} submit={submitSearch} />
        <div className={styles.filters} role="group" aria-label="中文名核验状态">
          {(Object.keys(filters) as AuthorFilter[]).map(value => <button key={value} type="button" aria-pressed={filter === value} onClick={() => applyFilter(value)}>
            {filters[value]} {counts[value]}
          </button>)}
        </div>
        {!current ? <p className={styles.muted} role="status">正在检索作者库…</p>
          : current.error ? <div><p className={styles.error} role="alert">{current.error}</p>
            <button type="button" onClick={() => setAttempt(previous => previous + 1)}>重试检索</button></div>
            : <ul className={styles.results}>{visible.map(author => <li key={author.id}>
              <RouteLink navigation={navigation} to={authorHref(author.id)} aria-current={author.id === selected ? 'page' : undefined}>
                <span className={styles.identity}><strong>{author.canonical_name_zh || author.canonical_name_en}</strong>
                  {author.canonical_name_zh && <small>{author.canonical_name_en}</small>}
                </span>
                <span className={`${styles.status} ${isVerified(author) ? styles.verified : ''}`}>{isVerified(author) ? '已核实' : '待核验中文名'}</span>
                <span className={styles.line}>{author.affiliations.join(' · ') || '机构待补'}</span>
                {Boolean(author.papers?.length) && <span className={styles.line}>{author.papers?.map(paper => paper.title).join(' / ')}</span>}
              </RouteLink>
            </li>)}{!visible.length && <li className={styles.empty}>没有匹配的作者。</li>}</ul>}
      </aside>
      <AuthorProfile key={selected} id={selected} navigation={navigation} />
    </div>
  </section>
}

function AuthorSearch({ initial, submit }: { initial: string; submit: (value: string) => void }) {
  const [draft, setDraft] = useState(initial)
  return <form className={styles.search} onSubmit={event => { event.preventDefault(); submit(draft.trim()) }}>
    <input type="search" aria-label="搜索作者" placeholder="姓名、拼音、机构或论文…" maxLength={120}
      value={draft} onChange={event => setDraft(event.target.value)} />
    <button type="submit">搜索</button>
  </form>
}
