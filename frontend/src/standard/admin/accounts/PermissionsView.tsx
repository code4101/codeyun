import React, { useCallback, useMemo, useState } from 'react'
import { fetchAdminAccounts } from '@/api/admin'
import type { FeatureAccessContext } from '@/api/access'
import {
  fetchAdminAnonymousFeatureAccessContext, fetchAdminUserFeatureAccessContext, moveFeatureDirectoryNode,
  updateAdminAnonymousFeatureAccessContext, updateAdminUserFeatureAccessContext,
} from '@/api/adminFeatureAccess'
import { useCatalogAction } from '@/components/catalog/useCatalogAction'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import type { DirectoryDrop } from '@/features/access/directoryDrag'
import { permissionStateOptions, type PermissionViewState } from '@/features/access/permissionState'
import type { ReactRouteServices } from '@/router/reactRoute'
import { filterPermissionTree, indexPermissionTree, loadCollapsed, persistCollapsed } from './permissionTree'
import { PermissionRows } from './PermissionRows'

export default function PermissionsView({ route, navigation, refreshFeatureAccess, currentUserId }: ReactRouteServices & {
  currentUserId: number
}) {
  const directory = useCatalogResource(fetchAdminAccounts)
  const url = new URL(route.fullPath, window.location.origin)
  const requested = url.searchParams.get('user')
  const subjectId = directory.data?.find(account => account.id === Number(requested))?.id
  const unknownSubject = !!requested && subjectId === undefined
  const [collapsed, setCollapsed] = useState(loadCollapsed)
  const [states, setStates] = useState<ReadonlySet<PermissionViewState>>(() => new Set(permissionStateOptions.map(state => state.value)))

  function subjectPicker(disabled: boolean) {
    return <label className="admin-account-actions">配置对象
      <select aria-label="选择权限账号" disabled={disabled || directory.loading} value={subjectId ?? (unknownSubject ? 'missing' : '')}
        onChange={event => {
          const value = event.currentTarget.value
          if (value) url.searchParams.set('user', value)
          else url.searchParams.delete('user')
          navigation.replace(url.pathname + url.search + url.hash)
        }}>
        {unknownSubject && <option value="missing" disabled>账号不可用</option>}
        <option value="">游客（普通账号的默认权限）</option>
        {directory.data?.map(row => <option key={row.id} value={row.id}>
          {row.nickname?.trim() && row.nickname.trim() !== row.username.trim() ? `${row.nickname.trim()} · ` : ''}
          {row.username}{row.is_superuser ? '（超管）' : ''}
        </option>)}
      </select>
    </label>
  }
  function changeCollapsed(next: ReadonlySet<string>) {
    setCollapsed(next)
    persistCollapsed(next)
  }

  return <section className="admin-account-panel" aria-label="权限配置">
    {directory.loading && <p role="status">正在加载账号</p>}
    {directory.error && <p role="alert">{directory.error}{' '}<button type="button" onClick={directory.retry}>重试</button></p>}
    {directory.data && (unknownSubject ? <>{subjectPicker(false)}<p role="alert">请选择有效的账号或游客。</p></>
      : <PermissionsEditor key={subjectId ?? 'anonymous'} subjectId={subjectId} currentUserId={currentUserId}
        refresh={refreshFeatureAccess} subjectPicker={subjectPicker} collapsed={collapsed}
        setCollapsed={changeCollapsed} states={states} setStates={setStates} />)}
  </section>
}

function PermissionsEditor({ subjectId, currentUserId, refresh, subjectPicker, collapsed, setCollapsed, states, setStates }: {
  subjectId?: number; currentUserId: number; refresh: () => Promise<unknown>; subjectPicker: (busy: boolean) => React.ReactNode
  collapsed: ReadonlySet<string> | null; setCollapsed: (keys: ReadonlySet<string>) => void
  states: ReadonlySet<PermissionViewState>; setStates: (states: ReadonlySet<PermissionViewState>) => void
}) {
  const read = useCallback((signal: AbortSignal) => subjectId === undefined
    ? fetchAdminAnonymousFeatureAccessContext(signal) : fetchAdminUserFeatureAccessContext(subjectId, signal), [subjectId])
  const resource = useCatalogResource(read)
  const [saved, setSaved] = useState<{ initial: FeatureAccessContext; context: FeatureAccessContext } | null>(null)
  const context = saved && saved.initial === resource.data ? saved.context : resource.data
  const action = useCatalogAction()
  const tree = useMemo(() => indexPermissionTree(context?.items ?? []), [context])
  const filtered = useMemo(() => filterPermissionTree(context?.items ?? [], states), [context, states])
  const displayed = useMemo(() => indexPermissionTree(filtered).expandable, [filtered])
  const closed = collapsed ?? tree.expandable
  const allExpanded = [...displayed].every(key => !closed.has(key))

  function toggleFilter(state: PermissionViewState) {
    const next = new Set(states)
    if (next.has(state)) next.delete(state)
    else next.add(state)
    setStates(next)
    setCollapsed(new Set())
  }

  function toggleFolder(key: string) {
    const next = new Set(closed)
    if (next.has(key)) next.delete(key)
    else next.add(key)
    setCollapsed(next)
  }

  function saveDecision(key: string, decision: PermissionViewState, applyToDescendants = false) {
    if (!context || !resource.data) return
    const initial = resource.data
    const overrides = { ...context.overrides, [key]: decision }
    const root = applyToDescendants ? key : undefined
    void action.run(async signal => {
      const result = subjectId === undefined
        ? await updateAdminAnonymousFeatureAccessContext(overrides, root, signal)
        : await updateAdminUserFeatureAccessContext(subjectId, overrides, root, signal)
      if (signal.aborted) return
      setSaved({ initial, context: result })
      if (subjectId === undefined || subjectId === currentUserId) {
        try { await refresh() } catch { return '权限已保存，侧边栏同步失败' }
      }
      return '权限已保存'
    })
  }

  function moveDirectory({ key, targetKey, position }: DirectoryDrop) {
    const initial = resource.data
    if (!initial) return
    void action.run(async signal => {
      await moveFeatureDirectoryNode(key, targetKey, position, signal)
      if (signal.aborted) return
      const [updated, sidebar] = await Promise.allSettled([read(signal), refresh()])
      if (signal.aborted) return
      if (updated.status === 'fulfilled') setSaved({ initial, context: updated.value })
      if (updated.status === 'rejected' || sidebar.status === 'rejected') return '目录已保存，部分视图同步失败'
      return '目录已保存'
    })
  }

  return <>
    <div className="admin-account-actions">
      {subjectPicker(action.busy)}
      <div className="admin-account-actions" role="group" aria-label="筛选权限状态">
        {permissionStateOptions.map(({ value, label }) => <button key={value} type="button"
          data-permission-state={value} aria-pressed={states.has(value)} disabled={!context}
          onClick={() => toggleFilter(value)}>{label}</button>)}
      </div>
      {!!displayed.size && <button type="button" onClick={() => setCollapsed(allExpanded ? new Set(tree.expandable) : new Set())}>
        {allExpanded ? '收起全部' : '展开全部'}
      </button>}
    </div>
    {resource.loading && <p role="status">正在加载权限视图</p>}
    {resource.error && <p role="alert">{resource.error}{' '}<button type="button" onClick={resource.retry}>重试</button></p>}
    {action.error && <p role="alert">{action.error}</p>}
    {action.notice && <p role="status">{action.notice}</p>}
    {context && !filtered.length && <p>{states.size ? '没有符合当前筛选的权限项。' : '请至少选择一种权限状态。'}</p>}
    {context && !!filtered.length && <CatalogViewport label="权限目录" className="admin-permission-scroll">
      <PermissionRows filtered={filtered} nodes={tree.nodes} collapsed={closed} mismatched={tree.mismatched}
        subject={context.subject} busy={action.busy} toggleFolder={toggleFolder}
        saveDecision={saveDecision} moveDirectory={moveDirectory} />
    </CatalogViewport>}
  </>
}
