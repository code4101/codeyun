import React, { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { listGithubProjects, patchGithubProject, upsertGithubProject, type GithubProject, type GithubProjectQuery } from '@/api/githubProjects'
import { errorMessage } from '@/api/httpErrors'
import type { ReactRouteServices } from '@/router/reactRoute'
import { parseProjectInput } from './projectInput'
import { ProjectDetail, ProjectTable } from './ProjectWorkspace'
import styles from './projects.module.css'

type Filter = 'all' | 'pending' | 'done'
type Mutation = { kind: 'import' } | { kind: 'note'; projectId: number }
type Feedback = { text: string; error?: boolean }
const defaultQuery: GithubProjectQuery = { limit: 200 }

export default function GithubProjectsPage({ account }: ReactRouteServices) {
  useSyncExternalStore(account.subscribe, account.getSnapshot)
  const generation = account.getGeneration()
  return <ProjectPool key={generation} account={account} generation={generation} />
}

function ProjectPool({ account, generation }: Pick<ReactRouteServices, 'account'> & { generation: number }) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<Filter>('all')
  const [projects, setProjects] = useState<GithubProject[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [input, setInput] = useState('')
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState<Mutation | null>(null)
  const [loadError, setLoadError] = useState('')
  const [feedback, setFeedback] = useState<Feedback | null>(null)
  const appliedQuery = useRef(defaultQuery)
  const listRequest = useRef<AbortController | null>(null)
  const writeRequest = useRef<AbortController | null>(null)
  const activeAccount = useCallback(() => account.getGeneration() === generation, [account, generation])

  const refresh = useCallback(async (params: GithubProjectQuery, preferredId?: number) => {
    if (!activeAccount()) return
    listRequest.current?.abort()
    const request = new AbortController()
    listRequest.current = request
    appliedQuery.current = params
    setLoading(true)
    setLoadError('')
    try {
      const { items } = await listGithubProjects(params, request.signal)
      if (request.signal.aborted || !activeAccount()) return
      setProjects(items)
      setSelectedId(previous => {
        if (preferredId !== undefined && items.some(project => project.id === preferredId)) return preferredId
        return items.some(project => project.id === previous) ? previous : items[0]?.id ?? null
      })
    } catch (error) {
      if (!request.signal.aborted && activeAccount()) setLoadError(errorMessage(error))
    } finally {
      if (listRequest.current === request) {
        listRequest.current = null
        setLoading(false)
      }
    }
  }, [activeAccount])

  useEffect(() => {
    void refresh(defaultQuery)
    return () => {
      listRequest.current?.abort()
      writeRequest.current?.abort()
      listRequest.current = null
      writeRequest.current = null
    }
  }, [refresh])

  function search(nextFilter: Filter) {
    if (writeRequest.current) return
    setFilter(nextFilter)
    void refresh({ ...defaultQuery, q: query.trim(), needs_review: nextFilter === 'all' ? null : nextFilter === 'pending' })
  }

  async function mutate(operation: Mutation, write: (request: AbortController) => Promise<void>) {
    if (listRequest.current || writeRequest.current || !activeAccount()) return
    const request = new AbortController()
    writeRequest.current = request
    setRunning(operation)
    setFeedback(null)
    try {
      await write(request)
    } catch (error) {
      if (!request.signal.aborted && activeAccount()) setFeedback({ text: errorMessage(error), error: true })
    } finally {
      if (writeRequest.current === request) {
        writeRequest.current = null
        setRunning(null)
      }
    }
  }

  function importProject() {
    const payload = parseProjectInput(input)
    if (!payload) {
      setFeedback({ text: input.trim() ? '请输入 repo id owner/repo，或粘贴 GitHub API JSON。' : '先输入项目。', error: true })
      return
    }
    void mutate({ kind: 'import' }, async request => {
      const result = await upsertGithubProject(payload, request.signal)
      if (request.signal.aborted || !activeAccount()) return
      setInput('')
      setFeedback({ text: result.created ? '已加入项目池' : result.changed ? '已记录更新' : '已更新来源' })
      await refresh(appliedQuery.current, result.item.id)
    })
  }

  function saveNote(project: GithubProject, note: string, markAnalyzed: boolean) {
    void mutate({ kind: 'note', projectId: project.id }, async request => {
      const result = await patchGithubProject(project.id, {
        analysis_note: note,
        needs_review: markAnalyzed ? false : project.needs_review,
      }, request.signal)
      if (request.signal.aborted || !activeAccount()) return
      setProjects(previous => previous.map(item => item.id === result.id ? result : item))
      setFeedback({ text: markAnalyzed ? '已保存并标记已分析' : '分析已保存' })
      const expected = appliedQuery.current.needs_review
      if (typeof expected === 'boolean' && expected !== result.needs_review) await refresh(appliedQuery.current)
    })
  }

  const selected = projects.find(project => project.id === selectedId)
  return <section className={styles.page} aria-labelledby="github-projects-title">
    <h1 id="github-projects-title">GitHub 项目池</h1>
    <form className={styles.toolbar} onSubmit={event => { event.preventDefault(); search(filter) }}>
      <input className={styles.query} type="search" aria-label="搜索项目" placeholder="搜索项目、描述、语言" value={query}
        onChange={event => setQuery(event.target.value)} />
      <select aria-label="分析状态" value={filter} disabled={running !== null} onChange={event => search(event.target.value as Filter)}>
        <option value="all">全部</option><option value="pending">待分析</option><option value="done">已分析</option>
      </select>
      <button type="submit" disabled={running !== null}>查询</button>
    </form>
    <form className={styles.toolbar} onSubmit={event => { event.preventDefault(); importProject() }}>
      <input className={styles.importInput} aria-label="添加项目" placeholder="repo id owner/repo，或粘贴 GitHub API JSON"
        value={input} disabled={running?.kind === 'import'} onChange={event => setInput(event.target.value)} />
      <button type="submit" className={styles.primary} disabled={loading || running !== null}>{running?.kind === 'import' ? '保存中…' : '保存'}</button>
    </form>
    {loadError && <p className={styles.error} role="alert">{loadError}</p>}
    {feedback && <p className={feedback.error ? styles.error : styles.success} role={feedback.error ? 'alert' : 'status'}>{feedback.text}</p>}
    <ProjectTable projects={projects} selectedId={selectedId} select={setSelectedId} loading={loading} />
    {selected && <ProjectDetail key={selected.id} project={selected} disabled={loading || running !== null}
      saving={running?.kind === 'note' && running.projectId === selected.id}
      onSave={(note, markAnalyzed) => saveNote(selected, note, markAnalyzed)} />}
  </section>
}
