import React, { useEffect, useId, useRef, useState } from 'react'
import { fetchAccountUserOptions, type AccountUserOption } from '@/api/accountUsers'
import {
  fetchSheetAccess, fetchWorkbookAccess, updateSheetAccess, updateWorkbookAccess,
  type NoteSheetAccessCapabilities, type NoteSheetResourceAccess, type NoteSheetResourceAccessGrantUpdate,
  type NoteSheetResourceRole, type NoteSheetResourceType,
} from '@/api/noteSheets'
import { errorMessage } from '@/api/httpErrors'
import { accessRoleLabel } from './workbookWorkspaceState'
import { createUuid } from '@/utils/randomId'
import { WorkbookDialog } from './WorkbookControls'

type GrantRole = Exclude<NoteSheetResourceRole, 'none'>
type Grant = { key: string; username: string; userId?: number; role: GrantRole }
export type WorkbookAccessTarget = { type: NoteSheetResourceType; id: number; title: string }

function GrantUser({ grant, update, omitted }: {
  grant: Grant
  update: (grant: Grant) => void
  omitted: string[]
}) {
  const id = useId()
  const [query, setQuery] = useState<string | null>(null)
  const [options, setOptions] = useState<AccountUserOption[]>([])
  useEffect(() => {
    if (query == null) return
    let current = true
    const timer = setTimeout(() => {
      void fetchAccountUserOptions(query).then(response => { if (current) setOptions(response.users) })
        .catch(() => { if (current) setOptions([]) })
    }, 180)
    return () => { current = false; clearTimeout(timer) }
  }, [query])
  return <>
    <input aria-label="指定用户" placeholder="选择用户" value={grant.username} list={id}
      onFocus={() => setQuery(grant.username)} onChange={event => {
        const username = event.currentTarget.value
        update({ ...grant, username, userId: options.find(user => user.username === username)?.id })
        setQuery(username)
      }} />
    <datalist id={id}>{options.filter(user => !omitted.includes(user.username)).map(user => (
      <option key={user.id} value={user.username}>{user.nickname}</option>
    ))}</datalist>
  </>
}

export function WorkbookAccessDialog({ target, close, saved, current, beforeSave }: {
  target: WorkbookAccessTarget
  close: () => void
  saved: (access: NoteSheetResourceAccess) => void
  current: () => boolean
  beforeSave: () => Promise<void>
}) {
  const [anonymous, setAnonymous] = useState<'none' | 'viewer'>('none')
  const [grants, setGrants] = useState<Grant[]>([])
  const [access, setAccess] = useState<NoteSheetAccessCapabilities>()
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const pending = useRef(false)
  const active = useRef(true)
  const { id, type } = target
  useEffect(() => {
    let mounted = true
    active.current = true
    const load = type === 'workbook' ? fetchWorkbookAccess : fetchSheetAccess
    void load(id).then(response => {
      if (!mounted || !current()) return
      if (!response.access.capabilities.can_manage_access) throw new Error('没有管理权限')
      setAccess(response.access.capabilities)
      setAnonymous(response.grants.some(grant => grant.subject_type === 'anonymous' && grant.role === 'viewer') ? 'viewer' : 'none')
      setGrants(response.grants.filter(grant => grant.subject_type === 'user').map(grant => ({
        key: grant.subject_key, username: grant.username, role: grant.role, userId: grant.subject_user_id ?? undefined,
      })))
    }).catch(error => { if (mounted && current()) setError(errorMessage(error)) })
      .finally(() => { if (mounted && current()) setLoading(false) })
    return () => { mounted = false; active.current = false }
  }, [id, type, attempt, current])

  async function save() {
    if (!current() || !access?.can_manage_access || pending.current) return
    pending.current = true
    setSaving(true)
    setError('')
    try {
      await beforeSave()
      if (!active.current || !current()) return
      const updates: NoteSheetResourceAccessGrantUpdate[] = anonymous === 'viewer' ? [{ subject_type: 'anonymous', role: 'viewer' }] : []
      const usernames = new Set<string>()
      for (const grant of grants) {
        const username = grant.username.trim()
        if (!username || usernames.has(username)) continue
        usernames.add(username)
        updates.push({ subject_type: 'user', username, subject_user_id: grant.userId, role: grant.role })
      }
      const update = type === 'workbook' ? updateWorkbookAccess : updateSheetAccess
      const response = await update(id, updates)
      if (active.current && current()) { saved(response.access); close() }
    } catch (error) {
      if (active.current && current()) setError(errorMessage(error))
    } finally {
      pending.current = false
      if (active.current && current()) setSaving(false)
    }
  }

  return <WorkbookDialog title={`设置权限：${target.title}`} close={close} busy={saving} onSubmit={event => { event.preventDefault(); void save() }}>
    {loading && <p role="status">正在加载权限…</p>}
    {error && <p role="alert">{error}</p>}
    {access && <fieldset disabled={saving}>
      <label>游客 <select value={anonymous} onChange={event => setAnonymous(event.currentTarget.value === 'viewer' ? 'viewer' : 'none')}>
        <option value="none">无权限</option><option value="viewer">只读</option>
      </select></label>
      <div className="workbook-grants-header"><span>指定用户</span><button type="button" onClick={() => {
        setGrants(items => [...items, { key: createUuid(), username: '', role: 'viewer' }])
      }}>添加</button></div>
      {grants.map(grant => <div className="workbook-grant-row" key={grant.key}>
        <GrantUser grant={grant} update={value => setGrants(items => items.map(item => item.key === value.key ? value : item))}
          omitted={grants.filter(item => item.key !== grant.key).map(item => item.username)} />
        <select aria-label="用户权限" value={grant.role} onChange={event => {
          const role = event.currentTarget.value as GrantRole
          setGrants(items => items.map(item => item.key === grant.key ? { ...item, role } : item))
        }}>{(['deny', 'viewer', 'editor', 'manager'] as const).map(role => <option key={role} value={role}>{accessRoleLabel(role)}</option>)}</select>
        <button type="button" aria-label="移除用户" onClick={() => setGrants(items => items.filter(item => item.key !== grant.key))}>−</button>
      </div>)}
    </fieldset>}
    <footer>
      <button type="button" disabled={saving} onClick={close}>取消</button>
      {access && <button type="submit" disabled={saving}>保存</button>}
      {!access && !loading && <button type="button" onClick={() => {
        setError(''); setLoading(true); setAttempt(value => value + 1)
      }}>重试</button>}
    </footer>
  </WorkbookDialog>
}
