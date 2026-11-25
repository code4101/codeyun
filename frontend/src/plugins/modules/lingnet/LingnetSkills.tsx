import React, { useEffect, useImperativeHandle, useRef, useState } from 'react'
import type { SkillFile, SkillItem } from '@lingnet/skillApi'
import { errorMessage } from '@/api/httpErrors'
import type { LingnetHostApi } from './lingnetHostApi'
import { LingnetMarkdownFile, type LingnetMarkdownFileHandle } from './LingnetMarkdownFile'
import { LingnetSkillFiles } from './LingnetSkillFiles'
import { pathContains, SessionDocumentDetail, type SessionDocumentContext } from './LingnetSessionDocument'
import './lingnetSkills.css'

const selectedKey = 'lingnet:skill'
const agents = [{ key: 'claude', label: 'Claude Code' }, { key: 'codex', label: 'Codex' }] as const
const sourceOrder = ['project', 'user', 'plugin', 'system']
const overrideLabels: Record<string, string> = { 'name-only': '只列名字', 'user-invocable-only': '只能手动调用' }
type SkillGroup = { key: string; label: string; source: SkillItem['source']; items: SkillItem[] }

function groupSkills(skills: SkillItem[], words: string[]) {
  return agents.map(agent => {
    const groups = new Map<string, SkillGroup>()
    for (const skill of skills) {
      const needle = `${skill.name} ${skill.description} ${skill.owner}`.toLowerCase()
      if (skill.agent !== agent.key || !words.every(word => needle.includes(word))) continue
      const split = skill.source === 'plugin' || skill.source === 'project'
      const key = `${skill.source}/${split ? skill.owner : ''}`
      let group = groups.get(key)
      if (!group) {
        const owner = skill.source === 'project' ? skill.owner.split(/[\\/]/).pop() : skill.owner.split('@')[0]
        group = { key: `${agent.key}/${key}`, label: split ? `${skill.source_label} · ${owner}` : skill.source_label,
          source: skill.source, items: [] }
        groups.set(key, group)
      }
      group.items.push(skill)
    }
    const ordered = [...groups.values()].sort((left, right) =>
      sourceOrder.indexOf(left.source) - sourceOrder.indexOf(right.source) || left.label.localeCompare(right.label))
    return { ...agent, groups: ordered, count: ordered.reduce((count, group) => count + group.items.length, 0) }
  }).filter(agent => agent.count > 0)
}

export default function LingnetSkills({ api, signal, context }: {
  api: LingnetHostApi; signal: AbortSignal; context?: SessionDocumentContext
}) {
  const { cwd, agent } = context ?? {}
  const [skills, setSkills] = useState<SkillItem[]>()
  const [selected, setSelected] = useState(() => {
    try { return localStorage.getItem(selectedKey) ?? '' } catch { return '' }
  })
  const [query, setQuery] = useState('')
  const [picker, setPicker] = useState(false)
  const [folded, setFolded] = useState<ReadonlySet<string>>(new Set())
  const [directory, setDirectory] = useState<{ id: string; names: string[] }>()
  const [choice, setChoice] = useState('')
  const [detail, setDetail] = useState<{ id: string; name: string; file: SkillFile }>()
  const [catalogError, setCatalogError] = useState('')
  const [directoryError, setDirectoryError] = useState('')
  const [fileError, setFileError] = useState('')
  const [actionError, setActionError] = useState('')
  const [catalogRetry, reloadCatalog] = useState(0)
  const [directoryRetry, reloadDirectory] = useState(0)
  const [fileRetry, reloadFile] = useState(0)
  const [saving, setSaving] = useState(false)
  const [toggling, setToggling] = useState(false)
  const pendingToggle = useRef(false)
  const request = useRef(0)
  const document = useRef<LingnetMarkdownFileHandle>(null)
  const pickerButton = useRef<HTMLButtonElement>(null)
  const busy = saving || toggling
  const skill = skills?.find(item => item.id === selected) ?? skills?.[0]
  const id = skill?.id
  const names = directory && directory.id === id ? directory.names : undefined
  const name = names ? (names.includes(choice) ? choice : names[0] ?? 'SKILL.md') : undefined
  const file = detail && detail.id === id && detail.name === name ? detail.file : undefined

  useEffect(() => {
    if (!id) return
    try { localStorage.setItem(selectedKey, id) } catch { /* Storage is optional. */ }
  }, [id])

  useEffect(() => {
    const version = ++request.current
    const current = () => request.current === version && !signal.aborted
    setCatalogError('')
    void api.skills(cwd).then(next => {
      if (current()) setSkills(next.filter(item => (!agent || item.agent === agent)
        && (!cwd || item.source !== 'project' || pathContains(item.owner, cwd))))
    })
      .catch(error => { if (current()) setCatalogError(errorMessage(error)) })
    return () => { request.current++ }
  }, [api, signal, cwd, agent, catalogRetry])

  useEffect(() => {
    if (!id) return
    let live = true
    setDirectory(undefined)
    setDirectoryError('')
    void api.skillFiles(id).then(next => { if (live && !signal.aborted) setDirectory({ id, names: next }) })
      .catch(error => { if (live && !signal.aborted) setDirectoryError(errorMessage(error)) })
    return () => { live = false }
  }, [api, signal, id, directoryRetry])

  useEffect(() => {
    if (!id || !name) return
    let live = true
    setDetail(undefined)
    setFileError('')
    void api.skillFile(id, name).then(next => { if (live && !signal.aborted) setDetail({ id, name, file: next }) })
      .catch(error => { if (live && !signal.aborted) setFileError(errorMessage(error)) })
    return () => { live = false }
  }, [api, signal, id, name, fileRetry])

  const canLeave = () => !busy && (document.current?.confirmLeave() ?? true)
  useImperativeHandle(context?.leave, () => canLeave)

  function select(next: string) {
    if (next === id) { setPicker(false); return }
    if (!canLeave()) return
    setSelected(next)
    setChoice('')
    setActionError('')
    setPicker(false)
  }

  async function toggle(item: SkillItem, enabled: boolean) {
    if (busy || pendingToggle.current || signal.aborted) return
    request.current++
    pendingToggle.current = true
    setToggling(true)
    setActionError('')
    try {
      const updated = await api.setSkillEnabled(item.id, enabled)
      setSkills(previous => previous?.map(entry => entry.id === updated.id ? updated : entry))
    } catch (reason) {
      if (!signal.aborted) setActionError(errorMessage(reason))
    } finally {
      pendingToggle.current = false
      if (!signal.aborted) setToggling(false)
    }
  }

  const words = query.toLowerCase().trim().split(/\s+/).filter(Boolean)
  const groups = groupSkills(skills ?? [], words)
  const enablement = (item: SkillItem) => <input type="checkbox" role="switch" aria-label={`启用 ${item.name}`}
    checked={item.enabled} disabled={busy} onChange={event => void toggle(item, event.target.checked)} />

  return <div className="lingnet-skills">
    <aside className="lingnet-skills-sidebar" aria-label="技能列表" data-open={picker}
      onBlur={event => { if (picker && !event.currentTarget.contains(event.relatedTarget)) setPicker(false) }}
      onKeyDown={event => {
        if (picker && event.key === 'Escape') { setPicker(false); pickerButton.current?.focus() }
      }}>
      <button type="button" ref={pickerButton} className="lingnet-skills-picker" aria-expanded={picker} aria-label="选择技能"
        onClick={() => setPicker(open => !open)}>{skill?.name ?? '选择技能'} <span aria-hidden="true">⌄</span></button>
      <div className="lingnet-skills-catalog">
        <input type="search" placeholder="搜索名字、说明" aria-label="搜索技能" value={query}
          onChange={event => setQuery(event.target.value)} />
        <div className="lingnet-skills-list">
          {groups.map(agent => <section key={agent.key}>
            <h3>{agent.label} <small>{agent.count}</small></h3>
            {agent.groups.map(group => {
              const closed = !words.length && (folded.has(group.key) !== ['plugin', 'system'].includes(group.source))
              return <div key={group.key}>
                <button type="button" className="lingnet-skills-group" title={group.items[0]?.owner} aria-expanded={!closed}
                  onClick={() => setFolded(previous => {
                    const next = new Set(previous)
                    if (!next.delete(group.key)) next.add(group.key)
                    return next
                  })}>
                  <span aria-hidden="true">{closed ? '›' : '⌄'}</span> {group.label} <small>{group.items.length}</small>
                </button>
                {!closed && group.items.map(item => <div className="lingnet-skills-row" key={item.id} data-selected={item.id === id}>
                  {enablement(item)}
                  <button type="button" title={item.description} disabled={busy} aria-current={item.id === id}
                    onClick={() => select(item.id)}>{item.name}</button>
                  {item.override && <small>{overrideLabels[item.override] ?? item.override}</small>}
                </div>)}
              </div>
            })}
          </section>)}
          {skills && !groups.length && <p>{skills.length ? '没有匹配的技能' : '没有找到技能'}</p>}
        </div>
      </div>
    </aside>
    <SessionDocumentDetail context={context}><section className="lingnet-skills-detail" aria-label="技能详情">
      {catalogError && <p role="alert">{catalogError} <button type="button" onClick={() => reloadCatalog(value => value + 1)}>重试</button></p>}
      {actionError && <p role="alert">{actionError}</p>}
      {skill && <>
        <header>
          <h3>{skill.name}</h3>
          <small>{agents.find(agent => agent.key === skill.agent)?.label} · {skill.source_label}</small>
          {!context && <label className="lingnet-skills-mobile-toggle">{enablement(skill)} 启用</label>}
          {skill.description && <p>{skill.description}</p>}
        </header>
        {directoryError ? <p role="alert">{directoryError} <button type="button" onClick={() => reloadDirectory(value => value + 1)}>重试</button></p>
          : names === undefined ? <p role="status">正在读取技能文件目录…</p> : <>
            {names.length > 0 && <LingnetSkillFiles key={id} names={names} active={name} location={skill.path}
              link={skill.link} disabled={busy} select={next => {
                if (next !== name && canLeave()) setChoice(next)
              }} />}
            {fileError ? <p role="alert">{fileError} <button type="button" onClick={() => reloadFile(value => value + 1)}>重试</button></p>
              : file ? <LingnetMarkdownFile ref={document} file={file} signal={signal} disabled={toggling} onSaving={setSaving}
                outlineTarget={context?.active ? context.outlineTarget : undefined}
                onSave={async (text, mtime) => {
                  if (!id || !name) return
                  setActionError('')
                  const updated = await api.saveSkillFile(id, file.name, text, mtime)
                  setDetail({ id, name, file: updated })
                  if (file.name === 'SKILL.md') reloadCatalog(value => value + 1)
                }} /> : <p role="status">正在读取技能文件…</p>}
          </>}
      </>}
      {!skill && !catalogError && <p role="status">{skills ? '选一个技能查看' : '正在加载技能…'}</p>}
    </section></SessionDocumentDetail>
  </div>
}
