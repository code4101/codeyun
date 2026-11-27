import React, { useEffect, useMemo, useRef, useState } from 'react'
import { getFanxiuResourceIconUrl } from '@/api/fanxiu/catalogCommon'
import type { FanxiuStorageBagItem } from '@/api/fanxiu/storageBag'
import { StandardPagination } from '@/components/StandardPagination'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref } from '@/router/resolveCompatibility'
import { buildFanxiuResourceHref } from '../resourceRenderer'
import { NativeCatalogSearch, normalizeWikiSearch, wikiQueryValue } from './NativeCatalogSearch'
import * as bag from './storageBagPresentation'
import { storageBagRows, useStorageBagSnapshot } from './useStorageBagSnapshot'
import './storageBagCatalog.css'

type Preferences = {
  mainGroup: string
  subGroups: Record<string, string>
  sortKey: bag.StorageBagSortKey
  sortOrder: 'asc' | 'desc'
  pageSize: number
}

function readPreferences(): Preferences {
  const key = bag.STORAGE_BAG_FILTER_STORAGE_KEY
  let saved: Record<string, unknown> = {}
  try { saved = JSON.parse(localStorage.getItem(key) || '{}') ?? {} } catch { /* Use defaults when the old preference is malformed. */ }
  const mainGroup = bag.normalizeStorageBagMainGroup(saved.mainGroup)
  const subGroups: Record<string, string> = {}
  if (saved.subGroups && typeof saved.subGroups === 'object') {
    for (const [key, value] of Object.entries(saved.subGroups)) {
      const group = bag.normalizeStorageBagMainGroup(key)
      const subgroup = bag.normalizeStorageBagSubGroup(group, value)
      if (group !== 'all' && subgroup) subGroups[group] = subgroup
    }
  }
  const legacySubgroup = bag.normalizeStorageBagSubGroup(mainGroup, saved.subGroup)
  if (mainGroup !== 'all' && legacySubgroup && !subGroups[mainGroup]) subGroups[mainGroup] = legacySubgroup
  const pageSize = Number(saved.pageSize)
  return { mainGroup, subGroups, sortKey: bag.normalizeStorageBagSortKey(saved.sortKey),
    sortOrder: saved.sortOrder === 'desc' ? 'desc' : 'asc',
    pageSize: bag.STORAGE_BAG_PAGE_SIZE_OPTIONS.includes(pageSize) ? pageSize : 50 }
}

function BagNote({ row, disabled, onSave }: { row: FanxiuStorageBagItem; disabled: boolean; onSave: (value: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null)
  return <textarea rows={1} maxLength={2000} value={draft ?? row.note ?? ''} title={draft ?? row.note ?? ''}
    aria-label={`${bag.storageBagItemName(row)}备注`} disabled={disabled}
    onChange={event => setDraft(event.target.value)} onBlur={() => {
      if (draft !== null) onSave(draft)
      setDraft(null)
    }} />
}

function ConfirmDelete({ row, close, remove }: { row: FanxiuStorageBagItem; close: () => void; remove: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!dialog.current?.open) dialog.current?.showModal()
    cancel.current?.focus()
  }, [])
  return <dialog ref={dialog} className="storage-bag-delete-dialog" aria-label="删除图鉴条目" onClose={close}>
    <h4>删除图鉴条目</h4>
    <p>从储物袋图鉴删除「{bag.storageBagItemName(row)}」({bag.storageBagItemId(row)})？以后 Runtime 再次发现时会重新加入。</p>
    <footer><button ref={cancel} type="button" onClick={() => dialog.current?.close()}>取消</button>
      <button className="storage-bag-confirm-delete" type="button" onClick={remove}>删除</button></footer>
  </dialog>
}

function BagItemName({ row }: { row: FanxiuStorageBagItem }) {
  const icon = getFanxiuResourceIconUrl(row.item?.icon)
  const id = bag.storageBagItemId(row)
  const name = bag.storageBagItemName(row)
  const className = `storage-bag-item-name ${bag.storageBagQualityClass(row)}`
  const text = <>{icon ? <img src={icon} alt="" /> : <span className="storage-bag-item-icon-placeholder" aria-hidden="true" />}{name}</>
  return id ? <a className={`${className} storage-bag-item-link`} href={buildFanxiuResourceHref('item', id)}>{text}</a>
    : <span className={className}>{text}</span>
}

export default function StorageBagCatalog({ account, route, navigation }: ReactRouteServices) {
  const routeQuery = wikiQueryValue(route.query.q)
  const [query, setQuery] = useState(routeQuery)
  const [prefs, setPrefs] = useState(readPreferences)
  const [allSubgroups, setAllSubgroups] = useState(false)
  const [page, setPage] = useState(1)
  const [deleting, setDeleting] = useState<FanxiuStorageBagItem | null>(null)
  const state = useStorageBagSnapshot(account)
  const rows = storageBagRows(state.bag)
  const counts = useMemo(() => bag.countStorageBagGroups(rows), [rows])
  const subgroups = useMemo(() => bag.getStorageBagSubGroupOptions(prefs.mainGroup, counts), [prefs.mainGroup, counts])
  const subgroup = allSubgroups ? '' : bag.resolveStorageBagSubGroup(prefs.mainGroup, subgroups, prefs.subGroups[prefs.mainGroup])
  const friendship = prefs.mainGroup === 'resource' && subgroup === '仙花'
  const filtered = useMemo(() => {
    const tokens = normalizeWikiSearch(query).toLowerCase().split(/\s+/).filter(Boolean)
    return rows.filter(row => {
      const group = bag.classifyStorageBagItem(row)
      if (prefs.mainGroup !== 'all' && prefs.mainGroup !== group.main) return false
      if (subgroup && subgroup !== group.sub) return false
      if (!tokens.length) return true
      const text = `${bag.storageBagText(row)} ${JSON.stringify(row.ext_summary ?? {})}`.toLowerCase()
      return tokens.every(token => text.includes(token))
    })
  }, [rows, prefs.mainGroup, subgroup, query])
  const sorted = useMemo(() => bag.sortStorageBagItems(filtered, prefs.sortKey, prefs.sortOrder), [filtered, prefs.sortKey, prefs.sortOrder])
  const pageCount = Math.max(1, Math.ceil(sorted.length / prefs.pageSize))
  const currentPage = Math.min(page, pageCount)
  const start = (currentPage - 1) * prefs.pageSize
  const syncing = state.pending.has('sync')
  const writable = !state.readDenied && !state.writeDenied && !state.loading && !syncing
  const live = state.bag
  const lastRouteQuery = useRef(routeQuery)

  useEffect(() => {
    if (lastRouteQuery.current !== routeQuery) {
      lastRouteQuery.current = routeQuery
      setQuery(routeQuery)
      setPage(1)
    }
  }, [routeQuery])
  useEffect(() => { if (page > pageCount) setPage(pageCount) }, [page, pageCount])
  useEffect(() => { if (state.readDenied || state.writeDenied) setDeleting(null) }, [state.readDenied, state.writeDenied])
  useEffect(() => {
    if (state.loading) return
    try { localStorage.setItem(bag.STORAGE_BAG_FILTER_STORAGE_KEY, JSON.stringify({ ...prefs, subGroup: subgroup })) }
    catch { /* The current view can still use its preferences. */ }
  }, [prefs, subgroup, state.loading])

  function filter(value: string) { setQuery(value); setPage(1) }
  function search(value: string) {
    filter(value)
    if (route.query.q !== undefined) {
      const next = { ...route.query }
      if (value.trim()) next.q = value.trim()
      else delete next.q
      navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, query: next, hash: route.hash }))
    }
  }
  function chooseMain(group: string) {
    setAllSubgroups(false)
    setPrefs(previous => ({ ...previous, mainGroup: group }))
    setPage(1)
  }
  function chooseSub(group: string) {
    setAllSubgroups(!group)
    if (group) setPrefs(previous => ({ ...previous, subGroups: { ...previous.subGroups, [previous.mainGroup]: group } }))
    setPage(1)
  }
  function sortButton(key: bag.StorageBagSortKey, label: string) {
    const active = prefs.sortKey === key
    return <button type="button" aria-label={label} aria-pressed={active}
      className={`storage-bag-sort-button${active ? ' active' : ''}${active && prefs.sortOrder === 'desc' ? ' descending' : ''}`}
      onClick={() => {
        setPrefs(previous => ({ ...previous, sortKey: key,
          sortOrder: active ? (previous.sortOrder === 'asc' ? 'desc' : 'asc') : bag.storageBagDefaultSortOrder(key) }))
        setPage(1)
      }}>{label}</button>
  }

  return <section className="wiki-storage-bag-catalog" aria-label="储物袋图鉴">
    <NativeCatalogSearch tab="storage_bag" query={query} placeholder="搜索储物袋物品 / 类型 / 品质 / ID" loading={state.loading}
      total={filtered.length} resultUnit="种道具" onChange={filter} onSearch={search} />
    <div className="storage-bag-workspace" aria-busy={state.loading}>
      <section className="storage-bag-summary">
        <div><h3>储物袋</h3>
          {live ? <span>图鉴 {live.atlas_count || 0} 种 · 当前 {live.current_type_count || 0} 种 · 数量为 0 的 {live.zero_count || 0} 种
            {state.state === 'complete' ? ' · Runtime 已同步' : ' · 上次完整同步'}
            {live.captured_at ? ` · ${bag.formatStorageBagTime(live.captured_at)}` : ''}</span>
            : state.readDenied ? null : <span>{state.state === 'runtime_unavailable'
              ? `请先在游戏中打开储物袋${state.reason ? ` · ${state.reason}` : ''}`
              : state.reason || (state.loading ? '正在读取储物袋缓存' : state.notice ? '' : '尚无储物袋缓存')}</span>}
        </div>
        <button type="button" className="storage-bag-sync" disabled={!writable || state.pending.size > 0}
          onClick={() => void state.sync()}>{syncing ? '同步中…' : '从游戏同步'}</button>
      </section>
      {state.notice && <div className={`storage-bag-notice ${state.notice.tone}`}
        role={state.notice.tone === 'error' ? 'alert' : 'status'}>{state.notice.message}</div>}
      {live && <>
        <section className="storage-bag-facts"><span>来源 <b>Runtime 增量图鉴</b></span>
          <span>当前物品格 <b>{live.stack_count || 0}</b></span>
          {!!live.unresolved_catalog_count && <span>缺少静态图鉴 <b>{live.unresolved_catalog_count}</b></span>}
        </section>
        <section className="storage-bag-groups">
          <div className="storage-bag-group-row" role="group" aria-label="大类">
            <button type="button" className={`facet-label storage-bag-group-label${prefs.mainGroup === 'all' ? ' active' : ''}`}
              aria-pressed={prefs.mainGroup === 'all'} onClick={() => chooseMain('all')}>大类</button>
            {bag.STORAGE_BAG_MAIN_GROUPS.filter(group => group.key !== 'all').map(group => <button key={group.key} type="button"
              className={`facet-option${prefs.mainGroup === group.key ? ' active' : ''}`} aria-pressed={prefs.mainGroup === group.key}
              onClick={() => chooseMain(group.key)}><span className="facet-option-label">{group.label}</span><small>{counts.main[group.key] || 0}</small></button>)}
          </div>
          {!!subgroups.length && <div className="storage-bag-group-row" role="group" aria-label="子类">
            <button type="button" className={`facet-label storage-bag-group-label${!subgroup ? ' active' : ''}`}
              aria-pressed={!subgroup} onClick={() => chooseSub('')}>子类</button>
            {subgroups.map(group => <button type="button" key={group} className={`facet-option${subgroup === group ? ' active' : ''}`}
              aria-pressed={subgroup === group} onClick={() => chooseSub(group)}><span className="facet-option-label">{group}</span>
              <small>{counts.sub[`${prefs.mainGroup}:${group}`] || 0}</small></button>)}
          </div>}
        </section>
        <section className="storage-bag-table-wrap">
          <table className="storage-bag-table">
            <thead><tr><th className="numeric-head">{sortButton('atlas_order', '#')}</th>
              <th>{sortButton('base_id', 'ID')}</th><th>{sortButton('name', '物品')}</th><th className="numeric-head">{sortButton('num', '数量')}</th>
              <th>{sortButton('average_yield', '平均收益')}</th><th className="storage-bag-auto-claim-head">{sortButton('auto_claim', '自动领取')}</th>
              {friendship && <th className="numeric-head">{sortButton('friendship', '友好度')}</th>}
              <th>{sortButton('type', '类型')}</th><th className="storage-bag-note-head">备注</th><th aria-label="操作" /></tr></thead>
            <tbody>{sorted.slice(start, start + prefs.pageSize).map(row => {
              const id = Number(bag.storageBagItemId(row))
              const absent = Number(row.num || 0) === 0
              const name = bag.storageBagItemName(row)
              const removing = state.pending.has(`delete:${id}`)
              const savingClaim = state.pending.has(`claim:${id}`)
              const savingNote = state.pending.has(`note:${id}`)
              const edit = writable && Number.isInteger(id) && id > 0 && !removing
              return <tr key={row.base_id ?? row.atlas_order} className={absent ? 'storage-bag-row-absent' : undefined}>
                <td className="storage-bag-index-cell">{row.atlas_order}</td><td className="storage-bag-id-cell">{bag.storageBagItemId(row) || '-'}</td>
                <td><BagItemName row={row} /></td><td className="numeric-cell">{bag.formatStorageBagValue(row.num)}</td><td>{row.average_yield || '—'}</td>
                <td className="storage-bag-auto-claim-cell"><input type="checkbox" checked={row.auto_claim === true}
                  aria-label={`${name}自动领取`} title={`${name}自动领取`} disabled={!edit || savingClaim}
                  onChange={event => void state.updateClaim(row, event.target.checked)} /></td>
                {friendship && <td className="numeric-cell">{bag.formatStorageBagValue(bag.storageBagFriendshipValue(row))}</td>}
                <td>{row.item?.type_name || '-'}</td><td className="storage-bag-note-cell">
                  <BagNote row={row} disabled={!edit || savingNote} onSave={value => void state.updateNote(row, value)} /></td>
                <td className="storage-bag-action-cell">{absent && <button type="button" className="storage-bag-delete-button"
                  disabled={!edit || savingNote || savingClaim} aria-label={`从图鉴删除 ${name}`} title={`从图鉴删除 ${name}`}
                  onClick={() => setDeleting(row)}>−</button>}</td>
              </tr>
            })}</tbody>
          </table>
          {!!sorted.length && <div className="storage-bag-pagination"><StandardPagination total={sorted.length} page={currentPage}
            pageSize={prefs.pageSize} pageSizeOptions={bag.STORAGE_BAG_PAGE_SIZE_OPTIONS} onPageChange={setPage}
            onPageSizeChange={pageSize => { setPrefs(previous => ({ ...previous, pageSize })); setPage(1) }} /></div>}
          {friendship && <div className="storage-bag-extension"><span>总友好度</span>
            <b>{bag.formatStorageBagValue(filtered.reduce((sum, row) => sum + bag.storageBagTotalFriendshipValue(row), 0))}</b></div>}
          {!filtered.length && <div className="empty-state">没有匹配的储物袋物品</div>}
        </section>
      </>}
    </div>
    {deleting && writable && <ConfirmDelete row={deleting} close={() => setDeleting(null)}
      remove={() => { const row = deleting; setDeleting(null); void state.remove(row) }} />}
  </section>
}
