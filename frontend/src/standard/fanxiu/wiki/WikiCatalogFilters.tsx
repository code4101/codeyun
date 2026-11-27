import React, { type CSSProperties } from 'react'
import type { WikiCatalogFacetRow } from './wikiCatalogContract'
import './wikiCatalogFilters.css'

function FilterRow({ row }: { row: WikiCatalogFacetRow }) {
  if (row.kind === 'server') return <div className="facet-row">
    <span className="facet-label">区服</span>
    <span className="facet-options">
      <select className="facet-select" aria-label="区服" value={row.value} onChange={event => row.choose(event.target.value)}>
        {row.options.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
    </span>
  </div>
  if (row.kind === 'view') return <div className="facet-row">
    <span className="facet-label">视图</span>
    <span className="facet-options activity-view-tabs" role="tablist" aria-label="活动显示模式">
      {row.options.map(option => <button key={option.value} type="button" role="tab"
        className={`facet-option activity-view-tab${row.value === option.value ? ' active' : ''}`}
        aria-selected={row.value === option.value} aria-pressed={row.value === option.value} onClick={option.choose}>
        {option.label}
      </button>)}
    </span>
  </div>
  if (row.kind === 'range') return <div className="facet-row">
    <span className="facet-label">范围</span>
    <span className="facet-options">
      {row.scheduleCount !== undefined && <span className="facet-option read-only">
        <span className="facet-option-label">服务端日程</span><small>{row.scheduleCount}</small>
      </span>}
      <button className={`facet-option${row.hideOlder ? ' active' : ''}`} type="button"
        aria-pressed={row.hideOlder} onClick={row.toggleOlder}>
        <span className="facet-option-label">隐藏时间超过30天</span><small>{row.visibleCount}</small>
      </button>
    </span>
  </div>
  return <div className="facet-row" role="group" aria-label={row.label}>
    <span className="facet-label">{row.label}</span>
    <span className="facet-options">
      <button type="button" className={`facet-option${row.value ? '' : ' active'}`}
        aria-pressed={!row.value} onClick={() => row.choose('')}>全部</button>
      {row.options.map(option => {
        const active = row.value === option.value
        return <button type="button" key={option.value} className={`facet-option${active ? ' active' : ''}`}
          aria-pressed={active} disabled={!active && option.count <= 0}
          style={option.color ? { '--facet-option-color': option.color } as CSSProperties : undefined}
          onClick={() => row.choose(option.value)}>
          {option.html === undefined ? <span className="facet-option-label">{option.label}</span>
            : <span className="facet-option-label" dangerouslySetInnerHTML={{ __html: option.html }} />}
          <small>{option.count}</small>
        </button>
      })}
      {row.more && <button type="button" className="facet-option facet-more-option"
        onClick={row.more.toggle}>{row.more.label}</button>}
    </span>
  </div>
}

export function WikiCatalogFilters({ rows }: { rows: WikiCatalogFacetRow[] }) {
  return <div className="facet-panel wiki-catalog-filters">
    {rows.map(row => <FilterRow row={row} key={row.kind === 'options' ? row.key : row.kind} />)}
  </div>
}
