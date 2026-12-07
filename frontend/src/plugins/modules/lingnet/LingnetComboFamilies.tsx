import React, { useEffect, useState } from 'react'
import { FAMILY, OTHER, configuredFamily, familyOf, familyOrder, groupModels, resourceFamilies } from '@lingnet/combosPresentation'
import type { ComboViewProps } from './LingnetComboMatrix'
import { LingnetComboDialog } from './LingnetComboDialog'
import { useComboReorder } from './useComboReorder'
import { ComboScroll } from './ComboScroll'

type Modal = ComboViewProps & { close: () => void }

export function LingnetFamilyChoice({ view, api, save, pending, close, resourceId }: Modal & { resourceId?: string }) {
  const [query, setQuery] = useState('')
  const drag = useComboReorder()
  const resource = view.resources.find(item => item.id === resourceId)
  const order = familyOrder(view)
  const rows: { family: string; enabled: boolean; count: number; models?: string[] }[] = resource
    ? resourceFamilies(resource).map(row => ({ ...row, count: row.models.length }))
      .sort((a, b) => b.count - a.count || a.family.localeCompare(b.family))
    : order.map(family => ({ family, enabled: view.families.includes(family), count: view.models.filter(model => familyOf(model) === family).length }))
  const selected = rows.filter(row => row.family.toLowerCase().includes(query.trim().toLowerCase()))
  const refreshId = resource && view.editable && !resource.disabled ? resource.id : undefined

  useEffect(() => {
    if (refreshId) void save(async () => { await api.syncChannelModels(refreshId, false) })
  }, [api, refreshId, save])

  function toggle(family: string, enabled: boolean) {
    void save(async current => {
      const shown = new Set(current.shown_families)
      const item = current.resources.find(resource => resource.id === resourceId)
      if (resourceId) {
        if (!item || !current.editable) return
        const families = new Set(resourceFamilies(item).filter(row => row.enabled).map(row => row.family))
        if (enabled) families.add(family)
        else families.delete(family)
        await api.saveChannel(item.id, { enabled_families: [...families] })
        if (!enabled || family === OTHER || current.families.includes(family)) return
      }
      if (enabled) shown.add(family)
      else shown.delete(family)
      await api.setComboFamilies([...shown])
    })
  }

  return <LingnetComboDialog title={resource ? `${resource.supplier_label ?? resource.label} · 模型家族` : '模型家族'} close={close}>
    {resource?.model_catalog?.error && <p>{resource.model_catalog.error}{resource.model_catalog.source_url?.startsWith('https://') && <>
      {' '}<a href={resource.model_catalog.source_url} target="_blank" rel="noreferrer">来源</a></>}</p>}
    {rows.length > 16 && <input type="search" aria-label="搜索家族" value={query} onChange={event => setQuery(event.currentTarget.value)} />}
    <ComboScroll className="combo-catalog">{selected.map(({ family, enabled, count, models }) => {
      const configured = !resource && configuredFamily(view, family)
      return <div key={family}><label title={configured ? '移除家族配置后可隐藏' : undefined}
        {...(!resource && drag('families', family, order, pending, order => {
          void save(async () => { await api.setComboLayout('families', order) })
        }))}>
        <input type="checkbox" checked={enabled} disabled={pending || configured || Boolean(resource && !view.editable)}
          onChange={event => toggle(family, event.currentTarget.checked)} />{family === OTHER ? '其他型号' : family}
        {!!count && <span className="combo-label"> {count}</span>}
      </label>{!!models?.length && <details className="combo-model-preview">
        <summary>查看型号</summary><ul>{models.map(model => <li key={model}>{model}</li>)}</ul>
      </details>}</div>
    })}</ComboScroll>
    {resource && !rows.length && !pending && <p>尚未取得该供应的型号目录</p>}
  </LingnetComboDialog>
}

const pageSize = 48
export function LingnetFamilyCatalog({ view, api, save, pending, family, close }: Modal & { family: string }) {
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const drag = useComboReorder()
  const all = view.family_models[family] ?? []
  const filtered = all.filter(row => row.id.toLowerCase().includes(query.trim().toLowerCase()))
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize)), page = Math.min(index, pages - 1)
  const list = filtered.slice(page * pageSize, (page + 1) * pageSize)

  function persist(order: string[], enabled: string[]) {
    void save(async () => { await api.setFamilyModels(family, order, enabled) })
  }

  return <LingnetComboDialog title={`${family} 型号`} close={close}>
    <p>拖动排序，首个启用项为默认模型</p>
    {all.length > 40 && <input type="search" aria-label="搜索型号" value={query} onChange={event => {
      setQuery(event.currentTarget.value); setIndex(0)
    }} />}
    <ComboScroll className="combo-catalog">{list.map(row => <label key={row.id} title={row.id}
      {...drag(family, row.id, all.map(item => item.id), pending, order => persist(order, all.filter(item => item.enabled).map(item => item.id)))}>
      <input type="checkbox" checked={row.enabled} disabled={pending} onChange={event => {
        persist(all.map(item => item.id), all.filter(item => item.id === row.id ? event.currentTarget.checked : item.enabled).map(item => item.id))
      }} />{row.id}</label>)}</ComboScroll>
    {pages > 1 && <footer>
      <button type="button" aria-label="上一页" disabled={!page} onClick={() => setIndex(page - 1)}>‹</button>
      <span>{page + 1} / {pages}</span>
      <button type="button" aria-label="下一页" disabled={page + 1 >= pages} onClick={() => setIndex(page + 1)}>›</button>
    </footer>}
  </LingnetComboDialog>
}

export function LingnetAddComboRow({ view, api, save, pending, close }: Modal) {
  const [query, setQuery] = useState('')
  const groups = groupModels(view.models.filter(model => !view.routes[model]), view.family_models)
  const text = query.trim()
  const matches = groups.flatMap(group => [...(view.families.includes(group.family) ? [] : [FAMILY + group.family]), ...group.items])
    .filter(model => model.toLowerCase().includes(text.toLowerCase()))

  async function add(model: string) {
    const result = await save(async current => {
      if (!current.routes[model]) await api.saveRoute(model, { cells: {} })
    })
    if (result) close()
  }

  return <>
    <input type="search" aria-label="搜索或输入模型名" value={query} onChange={event => setQuery(event.currentTarget.value)}
      onKeyDown={event => {
        if (event.key === 'Enter' && !event.nativeEvent.isComposing && text && !pending) void add(text)
      }} />
    <ComboScroll className="combo-option-list">
      {text ? <>
        {matches.map(model => <button type="button" key={model} disabled={pending} onClick={() => void add(model)}>
          {model.startsWith(FAMILY) ? `${model.slice(1)} 全族` : model}</button>)}
        {!matches.includes(text) && <button type="button" disabled={pending || Boolean(view.routes[text])}
          onClick={() => void add(text)}>单配 {text}</button>}
      </> : groups.map(group => <div key={group.family} className="combo-option">
        <button type="button" disabled={pending || view.families.includes(group.family)} onClick={() => void add(FAMILY + group.family)}>{group.family} 全族</button>
        <details><summary>单配模型</summary><div className="combo-catalog">
          {group.items.map(model => <button type="button" key={model} disabled={pending} onClick={() => void add(model)}>{model}</button>)}
        </div></details>
      </div>)}
    </ComboScroll>
  </>
}
