import React, { useEffect, useState } from 'react'
import { getFanxiuProtocolSemantics, type FanxiuProtocolSemanticResponse as ProtocolResult,
  type FanxiuProtocolSemanticRow as ProtocolRow } from '@/api/fanxiu/processes'
import type { ReactRouteServices } from '@/router/reactRoute'
import { compatibilityHref, type BrowserQuery } from '@/router/resolveCompatibility'
import { rankingError } from '../schedule/rankingError'
import { NativeCatalogSearch, wikiQueryValue } from './NativeCatalogSearch'
import { PAGE_CONFIG_STORAGE_KEY } from './wikiTabs'
import { compactText } from './wikiPresentation'
import './pagedWikiCatalog.css'
import './wikiCatalogFacets.css'
import './protocolCatalog.css'

const defaultFeature = 'bluestarsea'
const defaultFeatures = [{ key: defaultFeature, title: 'BlueStarSea' }, { key: 'blld', title: 'BLLD' },
  { key: 'faze', title: 'Faze' }, { key: 'gongfa', title: 'Gongfa' }]
const facetLimit = 100
type Filter = { feature: string; role: string; operation: string; query: string }
type FacetKey = 'protocol:role' | 'protocol:operation'

function readPreferences() {
  try { return JSON.parse(localStorage.getItem(PAGE_CONFIG_STORAGE_KEY) ?? '{}') ?? {} }
  catch { return {} }
}

function CountedFacet({ label, counts, value, expanded, onChange, onToggle }: {
  label: string; counts?: Record<string, number>; value: string; expanded: boolean
  onChange: (value: string) => void; onToggle: () => void
}) {
  const options = Object.entries(counts ?? {}).filter(([key, count]) => count > 0 || key === value)
  const hidden = Math.max(0, options.length - facetLimit)
  const visible = expanded ? options : options.slice(0, facetLimit)
  const current = options.find(([key]) => key === value)
  if (current && !visible.includes(current)) visible.push(current)
  return <div className="facet-row" role="group" aria-label={label}>
    <span className="facet-label">{label}</span>
    <span className="facet-options">
      <button className="facet-option" type="button" aria-pressed={!value} onClick={() => onChange('')}>全部</button>
      {visible.map(([key, count]) => <button className="facet-option" type="button" key={key}
        aria-pressed={value === key} onClick={() => onChange(key)}><span>{key}</span><small>{count}</small></button>)}
      {(hidden > 0 || expanded) && <button className="facet-option facet-more-option" type="button" aria-expanded={expanded}
        onClick={onToggle}>{expanded ? '收起' : `更多 ${hidden}`}</button>}
    </span>
  </div>
}

function display(value: unknown) { return String(value ?? '').trim() || '-' }
function fields(row: ProtocolRow) { return row.write_fields || row.read_fields || row.assigned_fields || row.msg_fields || '' }

function ProtocolDetail({ row, result, feature }: { row: ProtocolRow; result: ProtocolResult; feature: string }) {
  const edges = (result.edges ?? []).filter(edge => edge.source === row.packet || edge.target === row.packet
    || (!!row.operation && (edge.source === row.operation || edge.evidence === row.operation)))
  const summary = [['方向', row.direction], ['操作', row.operation], ['角色', row.role], ['边界', row.authority_class],
    ['handler', row.handler_names || row.net_function], ['flow', row.flow_kind]]
  return <>
    <header className="protocol-detail-head"><div className="detail-title"><h3>{row.packet}</h3><div className="detail-meta">
      <span>ID {row.id || '-'}</span>{row.operation && <span>操作 {row.operation}</span>}
      {row.role && <span>角色 {row.role}</span>}{row.authority_class && <span>边界 {row.authority_class}</span>}
    </div></div></header>
    <section className="protocol-detail-grid">{summary.map(([label, value]) => <div key={label}>
      <span>{label}</span><strong>{display(value)}</strong>
    </div>)}</section>
    <section className="object-section protocol-section"><h4>字段</h4><p>{display(fields(row))}</p></section>
    {(row.state_sinks || row.semantic_note) && <section className="object-section protocol-section"><h4>状态与语义</h4>
      <p>{display(row.state_sinks || row.semantic_note)}</p>
      {row.state_sinks && row.semantic_note && <p className="protocol-note">{row.semantic_note}</p>}
    </section>}
    <section className="object-section protocol-section"><h4>相关边 {edges.length}</h4>
      {edges.length ? <div className="protocol-edge-list">{edges.map((edge, index) => <article key={`${edge.source}-${edge.edge}-${edge.target}-${index}`}>
        <strong>{edge.edge}</strong><span>{`${edge.source_type}:${edge.source} -> ${edge.target_type}:${edge.target}`}</span>
        {edge.evidence && <em>{edge.evidence}</em>}
      </article>)}</div> : <p>没有相关边</p>}
    </section>
    <details className="source-details"><summary>来源</summary><dl>
      <dt>协议</dt><dd>{result.title || feature}</dd><dt>Packet</dt><dd>{row.packet}</dd>
      <dt>语义表</dt><dd>{result.outputs?.semantics || '-'}</dd><dt>边表</dt><dd>{result.outputs?.edges || '-'}</dd>
    </dl></details>
  </>
}

export default function ProtocolCatalog({ account, navigation, route }: ReactRouteServices) {
  const routeQuery = wikiQueryValue(route.query.q)
  const routeId = wikiQueryValue(route.query.id)
  const [draft, setDraft] = useState(routeQuery)
  const [request, setRequest] = useState<Filter>(() => {
    const saved = readPreferences()
    return { query: routeQuery, feature: String(saved.protocolFeature || defaultFeature), role: String(saved.protocolRoleFilter ?? ''),
      operation: String(saved.protocolOperationFilter ?? '') }
  })
  const [expanded, setExpanded] = useState(() => {
    const rows = readPreferences().expandedFacetRows
    return { 'protocol:role': Boolean(rows?.['protocol:role']), 'protocol:operation': Boolean(rows?.['protocol:operation']) }
  })
  const [result, setResult] = useState<ProtocolResult>()
  const [finished, setFinished] = useState<{ request: Filter; error?: string }>()
  const loading = finished?.request !== request
  const error = !loading && finished?.error
  const rows = result?.items ?? []
  const selected = rows.find(row => row.packet === routeId) ?? rows[0]
  const features = result?.available_features?.length ? result.available_features : defaultFeatures

  useEffect(() => {
    setDraft(routeQuery)
    setRequest(previous => previous.query === routeQuery ? previous : { ...previous, query: routeQuery })
  }, [routeQuery])

  useEffect(() => {
    try {
      const saved = readPreferences()
      localStorage.setItem(PAGE_CONFIG_STORAGE_KEY, JSON.stringify({ ...saved,
        protocolFeature: request.feature, protocolRoleFilter: request.role, protocolOperationFilter: request.operation,
        expandedFacetRows: { ...saved.expandedFacetRows, ...expanded },
      }))
    } catch { /* Retain the current filters when local storage is unavailable. */ }
  }, [request.feature, request.role, request.operation, expanded])

  useEffect(() => {
    let disposed = false
    const generation = account.getGeneration()
    const current = () => !disposed && account.getGeneration() === generation
    void getFanxiuProtocolSemantics({ ...request, limit: 2000, edge_limit: 3000 }).then(data => {
      if (!current()) return
      setResult(data)
      setFinished({ request })
    }).catch(cause => {
      if (current()) setFinished({ request, error: rankingError(cause, '读取协议语义失败') })
    })
    return () => { disposed = true }
  }, [account, request])

  function replaceSelection(packet: string, text = routeQuery) {
    if (packet === routeId && text === routeQuery && route.query.tab === 'protocol') return
    const query: BrowserQuery = { ...route.query, tab: 'protocol' }
    if (packet) query.id = packet
    else delete query.id
    if (text) query.q = text
    else delete query.q
    navigation.replaceCurrent?.(route.fullPath, compatibilityHref({ path: route.path, hash: route.hash, query }))
  }

  useEffect(() => {
    if (!loading && !error) replaceSelection(selected?.packet ?? '')
  }, [loading, error, selected?.packet, routeId])

  function apply(patch: Partial<Filter>, text = draft) {
    const query = text.trim()
    setRequest({ ...request, ...patch, query })
    replaceSelection('', routeQuery ? query : '')
  }

  function toggleFacet(key: FacetKey) {
    setExpanded(previous => ({ ...previous, [key]: !previous[key] }))
  }

  return <section className="wiki-object-catalog protocol-catalog" aria-label="协议图鉴">
    <NativeCatalogSearch tab="protocol" query={draft} placeholder="搜索 packet / handler / 字段 / 语义" loading={loading}
      total={result?.counts?.filtered_rows ?? rows.length} onChange={setDraft} onSearch={value => { setDraft(value); apply({}, value) }} />
    {error && <p role="alert">{error}</p>}
    <div className="catalog-layout protocol-layout">
      <div className="facet-panel">
        <div className="facet-row" role="group" aria-label="协议"><span className="facet-label">协议</span>
          <span className="facet-options">{features.map(feature => <button type="button" className="facet-option" key={feature.key}
            aria-pressed={request.feature === feature.key} onClick={() => apply({ feature: feature.key, role: '', operation: '' })}>
            {feature.title}
          </button>)}</span>
        </div>
        <CountedFacet label="角色" counts={result?.counts?.by_role} value={request.role} expanded={expanded['protocol:role']}
          onChange={role => apply({ role })} onToggle={() => toggleFacet('protocol:role')} />
        <CountedFacet label="操作" counts={result?.counts?.by_operation} value={request.operation} expanded={expanded['protocol:operation']}
          onChange={operation => apply({ operation })} onToggle={() => toggleFacet('protocol:operation')} />
      </div>
      <div className="object-workspace protocol-workspace">
        <aside className="object-list" aria-label="协议列表" aria-busy={loading}><div className="object-list-scroll">
          {rows.map((row, index) => <button className="protocol-row" type="button" key={`${row.packet}-${index}`}
            aria-pressed={row.packet === selected?.packet} disabled={loading} onClick={() => replaceSelection(row.packet)}>
            <span className="protocol-row-title">{row.packet}</span>
            <span className="protocol-row-meta">{[row.operation, row.role, row.authority_class].filter(Boolean).join(' · ')}</span>
            <span className="protocol-row-preview">{compactText(row.semantic_note || row.state_sinks || fields(row), 110)}</span>
          </button>)}
          {!rows.length && <div className="empty-state">{loading ? '正在读取协议…' : '没有匹配协议'}</div>}
        </div></aside>
        <div className="object-detail" aria-label="协议详情">{selected && result
          ? <ProtocolDetail key={selected.packet} row={selected} result={result} feature={request.feature} />
          : <div className="empty-state">未选择协议</div>}
        </div>
      </div>
    </div>
  </section>
}
