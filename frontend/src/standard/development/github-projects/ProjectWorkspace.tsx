import React, { useState } from 'react'
import type { GithubProject } from '@/api/githubProjects'
import { formatChineseCompactNumber } from '@/utils/numberFormat'
import { githubProjectHref } from './projectInput'
import styles from './projects.module.css'

const columns = {
  stars: { title: 'Stars', value: (project: GithubProject) => project.stars },
  published: { title: '发布', value: (project: GithubProject) => Date.parse(project.created_at_github) || 0 },
  updated: { title: '更新', value: (project: GithubProject) => Date.parse(project.pushed_at || project.updated_at) || 0 },
}
type SortKey = keyof typeof columns
type Sort = { field: SortKey; descending: boolean }

function formatDate(value: string) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const part = (number: number) => String(number).padStart(2, '0')
  return `${date.getFullYear()}/${part(date.getMonth() + 1)}/${part(date.getDate())} ${part(date.getHours())}:${part(date.getMinutes())}`
}

export function ProjectTable({ projects, selectedId, select, loading }: {
  projects: GithubProject[]
  selectedId: number | null
  select: (id: number) => void
  loading: boolean
}) {
  const [sort, setSort] = useState<Sort | null>(null)
  const rows = sort ? [...projects].sort((left, right) => {
    const { value } = columns[sort.field]
    return (value(left) - value(right)) * (sort.descending ? -1 : 1)
  }) : projects

  function changeSort(field: SortKey) {
    setSort(current => current?.field !== field ? { field, descending: false }
      : current.descending ? null : { field, descending: true })
  }

  return <div className={styles.scroll} role="region" aria-label="GitHub 项目列表" aria-busy={loading} tabIndex={0}>
    <div className={styles.track}>
      <table className={styles.table} aria-label="已收录的 GitHub 项目">
        <thead><tr><th scope="col">项目</th><th scope="col">语言</th>
          {(Object.keys(columns) as SortKey[]).map(field => {
            const direction = sort?.field === field ? sort.descending ? 'descending' : 'ascending' : undefined
            return <th key={field} scope="col" aria-sort={direction}>
              <button type="button" onClick={() => changeSort(field)}>{columns[field].title}
                <span className={styles.sortMark} aria-hidden="true">{direction === 'ascending' ? '↑' : direction === 'descending' ? '↓' : '↕'}</span>
              </button>
            </th>
          })}
        </tr></thead>
        <tbody>{rows.map(project => {
          const href = githubProjectHref(project.full_name, project.html_url)
          return <tr key={project.id} data-selected={selectedId === project.id} onClick={() => select(project.id)}>
            <td>
              <button type="button" className={styles.projectName} aria-pressed={selectedId === project.id}>{project.full_name}</button>
              {href && <a href={href} target="_blank" rel="noopener noreferrer" aria-label={`打开 ${project.full_name}`}
                onClick={event => event.stopPropagation()}>↗</a>}
              {project.archived && <span className={styles.muted}>已归档</span>}
            </td>
            <td>{project.language}</td>
            <td className={styles.numeric} title={String(project.stars)}>{formatChineseCompactNumber(project.stars, 3)}</td>
            <td>{formatDate(project.created_at_github)}</td>
            <td>{formatDate(project.pushed_at || project.updated_at)}</td>
          </tr>
        })}</tbody>
      </table>
    </div>
    {!rows.length && <p className={styles.empty} role="status">{loading ? '正在读取项目…' : '没有匹配的项目'}</p>}
  </div>
}

export function ProjectDetail({ project, disabled, saving, onSave }: {
  project: GithubProject
  disabled: boolean
  saving: boolean
  onSave: (note: string, markAnalyzed: boolean) => void
}) {
  const href = githubProjectHref(project.full_name, project.html_url)
  const fields = [
    ['repo id', project.github_repo_id], ['主分支', project.default_branch || '—'],
    ['创建时间', formatDate(project.created_at_github)], ['推送时间', formatDate(project.pushed_at)],
    ['更新时间', formatDate(project.updated_at)], ['来源', project.source_refs.length], ['更新记录', project.update_notes.length],
  ] as const
  return <article className={styles.detail} aria-labelledby="github-project-detail-title">
    <header className={styles.detailHead}>
      <div><h2 id="github-project-detail-title">{project.full_name}</h2><p>{project.description || '无描述'}</p></div>
      {href && <a href={href} target="_blank" rel="noopener noreferrer">GitHub ↗</a>}
    </header>
    <dl className={styles.metadata}>{fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {project.topics.length > 0 && <ul className={styles.topics} aria-label="项目主题">{project.topics.map(topic => <li key={topic}>{topic}</li>)}</ul>}
    <AnalysisForm key={project.analysis_note} initialNote={project.analysis_note} disabled={disabled} saving={saving} onSave={onSave} />
  </article>
}

function AnalysisForm({ initialNote, disabled, saving, onSave }: {
  initialNote: string
  disabled: boolean
  saving: boolean
  onSave: (note: string, markAnalyzed: boolean) => void
}) {
  const [draft, setDraft] = useState(initialNote)
  return <form onSubmit={event => { event.preventDefault(); onSave(draft, false) }}>
    <textarea aria-label="分析备注" placeholder="分析备注" rows={9} value={draft} disabled={saving} onChange={event => setDraft(event.target.value)} />
    <div className={styles.actions}>
      <button type="submit" disabled={disabled}>{saving ? '保存中…' : '保存分析'}</button>
      <button className={styles.primary} type="button" disabled={disabled} onClick={() => onSave(draft, true)}>标记已分析</button>
    </div>
  </form>
}
