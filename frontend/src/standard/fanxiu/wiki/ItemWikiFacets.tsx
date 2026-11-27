import React, { type CSSProperties } from 'react'
import { getFanxiuResourceIconUrl } from '@/api/fanxiu/catalogCommon'
import type { FanxiuItemIconOption, FanxiuItemSearchResponse } from '@/api/fanxiu/items'
import { renderFanxiuTaggedRichText } from '../resourceRenderer'
import { getItemIconGroupTitle } from './itemWikiPresentation'
import { type ItemFacetKey, type ItemFilters } from './itemWikiFilters'
import { withDynamicFacetCounts } from './wikiFacetCounts'

const limit = 100
const facets = [
  { key: 'quality_name', options: 'quality_options', label: '品质', row: 'quality', rich: true },
  { key: 'icon_quality', options: 'icon_quality_options', label: '图标' },
  { key: 'icon_name', options: 'high_reuse_icon_options', label: '图标组', row: 'icon-name', icon: true, parent: 'icon_quality' },
  { key: 'small_icon_quality', options: 'small_icon_quality_options', label: '小图标' },
  { key: 'small_icon_name', options: 'high_reuse_small_icon_options', label: '小图标组', row: 'small-icon-name', icon: true, parent: 'small_icon_quality' },
  { key: 'type_key', options: 'type_options', label: '类型', row: 'type' },
  { key: 'sub_type_key', options: 'sub_type_options', label: '子类', row: 'sub-type' },
] as const

type FacetOption = { value: string; count: number; label?: string; rich_label?: string; color?: string; quality_color?: string }

function qualityStyle(option: FacetOption): CSSProperties | undefined {
  const color = String(option.color || option.quality_color || '').trim()
  const normalized = /^[0-9a-f]{3,8}$/i.test(color) ? `#${color}` : color
  return normalized ? { '--facet-option-color': normalized } as CSSProperties : undefined
}

export function ItemWikiFacets({ response, filters, expanded, toggle, choose }: {
  response?: FanxiuItemSearchResponse; filters: ItemFilters; expanded: Record<string, boolean>
  toggle: (row: string) => void; choose: (key: ItemFacetKey, value: string) => void
}) {
  return <div className="facet-panel">{facets.map(facet => {
    const value = filters[facet.key]
    if ('parent' in facet && filters[facet.parent] !== 'high_reuse' && !value) return null
    const row = 'row' in facet ? `item:${facet.row}` : ''
    const opened = !!expanded[row]
    const counted = withDynamicFacetCounts<FacetOption>(response?.[facet.options] ?? [], response?.facet_index ?? null, facet.key, filters)
    const options = row ? counted.filter(option => option.count > 0 || option.value === value) : counted
    const visible = !row || opened ? options : options.filter((option, index) => index < limit || option.value === value)
    const rich = 'rich' in facet
    const icon = 'icon' in facet
    return <div key={facet.key} className="facet-row" role="group" aria-label={facet.label}>
      <span className="facet-label">{facet.label}</span><span className="facet-options">
        <button className={`facet-option${value ? '' : ' active'}`} type="button" aria-pressed={!value}
          onClick={() => choose(facet.key, '')}>全部</button>
        {visible.map(option => {
          const label = option.label || option.value
          const selected = value === option.value
          return <button className={`facet-option${icon ? ' icon-facet-option' : ''}${selected ? ' active' : ''}`} type="button" key={option.value}
            aria-pressed={selected} disabled={option.count <= 0 && !selected} style={rich ? qualityStyle(option) : undefined}
            title={icon ? getItemIconGroupTitle(option as FanxiuItemIconOption) : undefined}
            onClick={() => choose(facet.key, option.value)}>
            {icon && <img className="icon-facet-preview" src={getFanxiuResourceIconUrl(option.value)} alt={option.value} loading="lazy" />}
            {rich ? <span className="facet-option-label"
              dangerouslySetInnerHTML={{ __html: renderFanxiuTaggedRichText(option.rich_label || label, { mapColors: false }) }} />
              : <span className="facet-option-label">{label}</span>}
            <small>{option.count}</small>
          </button>
        })}
        {row && (options.length > limit || opened) && <button type="button" className="facet-option facet-more-option"
          onClick={() => toggle(row)}>{opened ? '收起' : `更多 ${options.length - limit}`}</button>}
      </span>
    </div>
  })}</div>
}
