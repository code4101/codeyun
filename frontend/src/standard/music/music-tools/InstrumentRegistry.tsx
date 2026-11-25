import React, { useEffect, useMemo, useState } from 'react'
import { getMusicInstrumentRegistry, type MusicInstrumentRecord } from '@/api/musicTools'
import { CatalogViewport } from '@/components/catalog/CatalogViewport'
import { useCatalogPaneHeight } from '@/components/catalog/useCatalogPaneHeight'
import { useCatalogResource } from '@/components/catalog/useCatalogResource'
import {
  bayinSummary, buildInstrumentPivot, chineseInstrumentName, compactList, DEFAULT_COLLAPSED_INSTRUMENT_ROLES,
  filterInstruments, gmSummary, hornbostelSummary, instrumentDescription, musescoreSummary, roleSummary,
  sourceSummary, topClassSummary, translateInstrumentRole, translateInstrumentSource, type InstrumentColumnMode,
} from './instrumentModel'
import './instrumentRegistry.css'

const emptyInstruments: MusicInstrumentRecord[] = []
const roleStorageKey = 'codeyun.music-tools.instrument-role-collapse.v2'
const groupStorageKey = 'codeyun.music-tools.instrument-cell-group-collapse.v1'

function useStoredToggles(key: string, defaults: string[] = []) {
  const [values, setValues] = useState<string[]>(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key) ?? 'null')
      if (Array.isArray(saved)) return saved.filter((value): value is string => typeof value === 'string')
    } catch { /* The registry still works with the default expansion state. */ }
    return defaults
  })
  return {
    values,
    toggle(value: string) {
      const next = values.includes(value) ? values.filter(item => item !== value) : [...values, value]
      setValues(next)
      try { localStorage.setItem(key, JSON.stringify(next)) } catch { /* Keep the in-memory preference. */ }
    },
  }
}

const availableHeight = (viewport: number) => Math.max(520, viewport - (window.innerWidth < 960 ? 230 : 190))

export function InstrumentRegistry() {
  const { data, loading, error, retry } = useCatalogResource(getMusicInstrumentRegistry)
  const [search, setSearch] = useState('')
  const [source, setSource] = useState('')
  const [role, setRole] = useState('')
  const [mode, setMode] = useState<InstrumentColumnMode>('modern')
  const [selectedId, setSelectedId] = useState('')
  const collapsedRoles = useStoredToggles(roleStorageKey, DEFAULT_COLLAPSED_INSTRUMENT_ROLES)
  const expandedGroups = useStoredToggles(groupStorageKey)
  const records = data?.instruments ?? emptyInstruments
  const sources = useMemo(() => [...new Set(records.flatMap(item => item.sources))].sort(), [records])
  const roles = useMemo(() => [...new Set(records.flatMap(item => item.derived_roles))].sort(), [records])
  const filtered = useMemo(() => filterInstruments(records, search, source, role), [records, search, source, role])
  const { columns, rows } = useMemo(() => buildInstrumentPivot(filtered, mode), [filtered, mode])
  const selected = filtered.find(item => item.id === selectedId)
  const pane = useCatalogPaneHeight({
    storageKey: 'music-tools:instrument-registry:split-pane-height:v1',
    minimum: 240,
    adaptiveHeight: viewport => Math.max(320, Math.floor(availableHeight(viewport) * 0.46)),
    maximumHeight: viewport => Math.max(260, availableHeight(viewport) - (window.innerWidth < 960 ? 240 : 280)),
  })

  useEffect(() => {
    if (selectedId && !selected) setSelectedId('')
  }, [selectedId, selected])

  return <>
    <div className="registry-toolbar">
      <div className="registry-summary">
        <h2 className="registry-title">乐器资料表</h2>
        {data && <span className="registry-meta">{data.total} 条 · {data.generated_at}</span>}
      </div>
      <input className="registry-search" type="search" aria-label="搜索乐器、中文名、别名" placeholder="搜索乐器、中文名、别名"
        value={search} onChange={event => setSearch(event.target.value)} />
      <select className="registry-select" aria-label="来源" value={source} onChange={event => setSource(event.target.value)}>
        <option value="">全部来源</option>
        {sources.map(value => <option key={value} value={value}>{translateInstrumentSource(value)}</option>)}
      </select>
      <select className="registry-select" aria-label="角色" value={role} onChange={event => setRole(event.target.value)}>
        <option value="">全部角色</option>
        {roles.map(value => <option key={value} value={value}>{translateInstrumentRole(value)}</option>)}
      </select>
      <select className="registry-select" aria-label="分类体系" value={mode}
        onChange={event => setMode(event.target.value === 'bayin' ? 'bayin' : 'modern')}>
        <option value="modern">现代发声分类</option>
        <option value="bayin">中国八音</option>
      </select>
    </div>
    {data && <div className="registry-source-row">
      {Object.entries(data.source_counts).map(([source, count]) => <span key={source}>{translateInstrumentSource(source)} {count}</span>)}
    </div>}
    <div className={`instrument-split-view${pane.resizing ? ' is-resizing' : ''}`}>
      <section className="instrument-pivot-panel" id="instrument-pivot" style={{ height: pane.height }} aria-labelledby="instrument-pivot-title">
        <header className="pivot-title-row">
          <div>
            <h3 className="pivot-title" id="instrument-pivot-title">乐器透视图</h3>
            <div className="pivot-subtitle">左侧是用途角色，上方是{mode === 'bayin' ? '中国八音' : '发声分类'}。点击乐器查看说明。</div>
          </div>
          {data && <div className="pivot-count">{filtered.length} 个乐器</div>}
        </header>
        {loading && <p className="pivot-empty" role="status">正在加载乐器资料…</p>}
        {error && <p className="pivot-empty" role="alert">加载乐器资料表失败。 <button type="button" onClick={retry}>重试</button></p>}
        {data && rows.length === 0 && <p className="pivot-empty">没有符合筛选条件的乐器</p>}
        {rows.length > 0 && <CatalogViewport className="pivot-scroll" label="乐器分类透视表">
          <table className="pivot-table">
            <thead><tr>
              <th className="pivot-role-head" scope="col">角色</th>
              {columns.map(column => <th key={column} scope="col">{column}</th>)}
            </tr></thead>
            <tbody>{rows.map(row => {
              const expanded = !collapsedRoles.values.includes(row.role)
              return <tr key={row.role} className={expanded ? undefined : 'is-collapsed'}>
                <th className="pivot-role-cell" scope="row">
                  <button type="button" className="role-toggle" aria-expanded={expanded} onClick={() => collapsedRoles.toggle(row.role)}>
                    <span className="role-toggle-mark" aria-hidden="true">{expanded ? '-' : '+'}</span>
                    <span className="role-toggle-name">{row.role}</span><span className="role-toggle-count">{row.count}</span>
                  </button>
                </th>
                {columns.map(column => <td key={column}>{expanded && <div className="pivot-cell-tree">
                  {row.cells[column]?.map(group => {
                    const groupExpanded = expandedGroups.values.includes(group.key)
                    return <div className="cell-tree-group" key={group.key}>
                      <button type="button" className="cell-group-toggle" aria-expanded={groupExpanded} onClick={() => expandedGroups.toggle(group.key)}>
                        <span className="cell-group-mark" aria-hidden="true">{groupExpanded ? '-' : '+'}</span>
                        <span className="cell-group-title">{group.title}</span><span className="cell-group-count">{group.count}</span>
                      </button>
                      {groupExpanded && <div className="pivot-cell-list">{group.instruments.map(instrument => {
                        const active = selected?.id === instrument.id
                        return <button type="button" key={instrument.id} className={`instrument-chip${active ? ' active' : ''}`}
                          aria-pressed={active} onClick={() => setSelectedId(instrument.id)}>{chineseInstrumentName(instrument)}</button>
                      })}</div>}
                    </div>
                  })}
                </div>}</td>)}
              </tr>
            })}</tbody>
          </table>
        </CatalogViewport>}
      </section>
      <div className="instrument-splitter" role="separator" aria-label="调整乐器透视图高度" aria-orientation="horizontal"
        aria-controls="instrument-pivot" tabIndex={0} {...pane.separator}><span /></div>
      <InstrumentDetails selected={selected} close={() => setSelectedId('')} />
    </div>
  </>
}

function InstrumentDetails({ selected, close }: { selected: MusicInstrumentRecord | undefined; close: () => void }) {
  const details = selected ? [
    ['中文名', chineseInstrumentName(selected)],
    ['英文名', selected.name],
    ['常见别名', compactList(selected.aliases, 12) || '暂无'],
    ['用途角色', roleSummary(selected) || '未知'],
    ['发声分类', topClassSummary(selected) || '未分类'],
    ['八音分类', bayinSummary(selected) || '未归类'],
    ['分类编号', hornbostelSummary(selected) || '暂无'],
    ['谱表/软件', musescoreSummary(selected) || '暂无'],
    ['播放音色', gmSummary(selected) || '暂无'],
    ['资料来源', sourceSummary(selected) || '暂无'],
    ['说明', instrumentDescription(selected)],
  ] : []

  return <section className="instrument-detail-card" aria-label="乐器详情">
    <header className="instrument-detail-head">
      <div>
        <h3 className="instrument-detail-title">{selected ? chineseInstrumentName(selected) : '乐器详情'}</h3>
        {selected && <div className="instrument-detail-subtitle">{selected.name}</div>}
      </div>
      {selected && <button className="instrument-detail-close" type="button" onClick={close}>关闭</button>}
    </header>
    {selected ? <CatalogViewport label="乐器资料" className="instrument-kv-list">
      <dl>{details.map(([label, value]) => <div className="instrument-kv-item" key={label}>
        <dt className="detail-label">{label}</dt><dd>{value}</dd>
      </div>)}</dl>
    </CatalogViewport> : <div className="instrument-detail-empty">从上方透视图里选择一个乐器。</div>}
  </section>
}
