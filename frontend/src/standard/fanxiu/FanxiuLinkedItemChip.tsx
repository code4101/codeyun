import React, { type CSSProperties } from 'react'
import {
  getFanxiuResourceIconUrl,
} from '@/api/fanxiu/catalogCommon';
import {
  buildFanxiuResourceHref,
  cleanFanxiuDisplayText,
  cleanFanxiuPreview,
  encodeFanxiuDataText,
} from './resourceRenderer'

type LinkedItem = {
  id?: string | number | null
  name?: string | null
  count?: string | number | null
  icon?: string | null
  small_icon?: string | null
  description?: string | null
  quality_color?: string | null
}
import './fanxiuLinkedItem.css'

export function FanxiuLinkedItemChip({ item, compact = false, muted = false, plainCount = false, disableHover = false, className = '' }: {
  item: LinkedItem
  compact?: boolean
  muted?: boolean
  plainCount?: boolean
  disableHover?: boolean
  className?: string
}) {
  const id = String(item.id ?? '').trim()
  const name = cleanFanxiuPreview(item.name || item.id || '道具')
  const count = item.count == null || item.count === '' ? '' : ` ${plainCount ? '' : 'x'}${item.count}`
  const icon = getFanxiuResourceIconUrl(item.icon || item.small_icon)
  const color = String(item.quality_color || '').trim().replace(/^#/, '')
  const style = /^[0-9a-fA-F]{6}$/.test(color) ? { '--fanxiu-linked-item-color': `#${color}` } as CSSProperties : undefined
  const classes = ['fanxiu-linked-item', compact && 'compact', muted && 'muted', className].filter(Boolean).join(' ')
  const content = <>
    {icon && <span className="fanxiu-linked-item-icon">
      <img src={icon} alt={name} loading="lazy" onLoad={event => { event.currentTarget.style.display = '' }}
        onError={event => { event.currentTarget.style.display = 'none' }} />
    </span>}
    <span>{name}{count}</span>
  </>
  return id ? <a className={`${classes} clickable`} href={buildFanxiuResourceHref('item', id)} style={style}
    data-fanxiu-resource-link={disableHover ? undefined : '1'} data-wiki-resource-link={disableHover ? undefined : '1'}
    data-wiki-tab="item" data-wiki-id={id}
    data-wiki-title={name} data-wiki-alias={name} data-wiki-preview={encodeFanxiuDataText(cleanFanxiuDisplayText(item.description))}
    data-wiki-effect-text-preview="" data-wiki-effect-preview="" data-wiki-reward-preview="">{content}</a>
    : <span className={classes} style={style}>{content}</span>
}
