import React, { useEffect, useState } from 'react'
import {
  cleanFanxiuDisplayText,
  cleanFanxiuPreview,
  parseFanxiuEffectRows,
  parseFanxiuRewardRows,
} from './resourceRenderer'
import { FanxiuRenderedText } from './FanxiuRenderedText'

const resourceLink = 'a[data-fanxiu-resource-link="1"]'
const preview = '.fanxiu-resource-preview'
const margin = 16
const offset = 12
const tabLabels = { gongfa: '功法', item: '道具', lingjie: '灵界词条' }

function popupCoordinate(pointer: number, viewport: number, minimum: number, maximum: number) {
  const size = Math.min(maximum, Math.max(minimum, viewport - 2 * margin))
  const after = pointer + offset
  const before = pointer - size - offset
  const edge = Math.max(margin, viewport - size - margin)
  return Math.min(Math.max(after <= edge ? after : before, margin), edge)
}

function decodePreview(value = '') {
  try { return cleanFanxiuDisplayText(decodeURIComponent(value)) }
  catch { return cleanFanxiuDisplayText(value) }
}

function hoverData(link: HTMLAnchorElement, event: MouseEvent) {
  const data = link.dataset
  const tab = data.wikiTab
  const id = cleanFanxiuPreview(data.wikiId)
  if (!id || (tab !== 'gongfa' && tab !== 'item' && tab !== 'lingjie')) return null
  return {
    id,
    tab,
    label: tabLabels[tab],
    title: cleanFanxiuPreview(data.wikiTitle || link.textContent),
    description: decodePreview(data.wikiPreview),
    effect: decodePreview(data.wikiEffectTextPreview),
    effectRows: parseFanxiuEffectRows(data.wikiEffectPreview),
    rewardRows: parseFanxiuRewardRows(data.wikiRewardPreview),
    x: popupCoordinate(event.clientX, window.innerWidth, 220, 520),
    y: popupCoordinate(event.clientY, window.innerHeight, 160, 360),
    pinned: false,
  }
}

type HoverData = NonNullable<ReturnType<typeof hoverData>>

/** The container may be owned by React or an existing Vue wiki page. */
export function FanxiuResourceHover({ scope }: { scope: HTMLElement | null }) {
  const [hover, setHover] = useState<HoverData | null>(null)

  useEffect(() => {
    if (!scope) return
    function update(event: MouseEvent) {
      if (!(event.target instanceof Element) || event.target.closest(preview)) return
      const link = event.target.closest<HTMLAnchorElement>(resourceLink)
      setHover(previous => {
        if (previous?.pinned) return previous
        if (!link) return null
        if (previous && link.dataset.wikiTab === previous.tab && link.dataset.wikiId === previous.id) return previous
        return hoverData(link, event)
      })
    }
    function leave(event: MouseEvent) {
      const target = event.relatedTarget
      if (target instanceof Element && target.closest(`${resourceLink}, ${preview}`)) return
      setHover(previous => previous?.pinned ? previous : null)
    }
    function outside(event: MouseEvent) {
      if (event.target instanceof Element && event.target.closest(preview)) return
      setHover(previous => previous?.pinned ? null : previous)
    }
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape') setHover(previous => previous?.pinned ? null : previous)
    }
    scope.addEventListener('mouseover', update)
    scope.addEventListener('mouseout', leave)
    document.addEventListener('mousedown', outside, true)
    document.addEventListener('keydown', escape, true)
    return () => {
      scope.removeEventListener('mouseover', update)
      scope.removeEventListener('mouseout', leave)
      document.removeEventListener('mousedown', outside, true)
      document.removeEventListener('keydown', escape, true)
    }
  }, [scope])

  if (!hover) return null
  return <ResourcePreview
    hover={hover}
    onPin={() => setHover(current => current && { ...current, pinned: true })}
    onToggle={() => setHover(current => current && { ...current, pinned: !current.pinned })}
    onClose={() => setHover(null)}
  />
}

function ResourcePreview({ hover, onPin, onToggle, onClose }: {
  hover: HoverData
  onPin: () => void
  onToggle: () => void
  onClose: () => void
}) {
  const toggleLabel = hover.pinned ? '取消固定' : '固定悬浮窗'
  const empty = !hover.description && !hover.effect && !hover.effectRows.length && !hover.rewardRows.length
  return <div
    className={`fanxiu-resource-preview${hover.pinned ? ' is-pinned' : ''}`}
    style={{ left: hover.x, top: hover.y }}
    title={hover.pinned ? undefined : '点击固定悬浮窗'}
    onMouseDown={event => event.stopPropagation()}
    onClick={event => { event.stopPropagation(); onPin() }}
  >
    <div className="fanxiu-resource-preview-head">
      <div className="fanxiu-resource-preview-title">
        <span>{hover.label}</span>
        <strong>{hover.title}</strong>
      </div>
      <div className="fanxiu-resource-preview-actions">
        <button
          type="button" className={`fanxiu-resource-preview-action${hover.pinned ? ' active' : ''}`}
          title={toggleLabel} aria-label={toggleLabel} aria-pressed={hover.pinned}
          onClick={event => { event.stopPropagation(); onToggle() }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 1 1 8 0v4"/>
          </svg>
        </button>
        {hover.pinned && <button
          type="button" className="fanxiu-resource-preview-action" title="关闭" aria-label="关闭"
          onClick={event => { event.stopPropagation(); onClose() }}
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
            <path d="m6 6 12 12M18 6 6 18"/>
          </svg>
        </button>}
      </div>
    </div>
    {hover.description && <div className="fanxiu-resource-preview-text-list">
      <div className="fanxiu-resource-preview-text-row">
        <span>说明</span>
        <FanxiuRenderedText value={hover.description} compact />
      </div>
    </div>}
    {hover.effect && <div className="fanxiu-resource-preview-effect-summary">
      <span>效果</span>
      <FanxiuRenderedText className="fanxiu-resource-preview-effect-text" value={hover.effect} compact />
    </div>}
    {hover.effectRows.length > 0 && <ul className="fanxiu-resource-preview-effect-list">
      {hover.effectRows.map(row => <li key={row.key}><span>{row.name}</span><strong>{row.value}</strong></li>)}
    </ul>}
    {hover.rewardRows.length > 0 && <ul className="fanxiu-resource-preview-reward-list">
      {hover.rewardRows.map(row => <li key={`${row.id}-${row.count}`}>
        <span>{row.name || row.id}</span>{row.count && <strong>x{row.count}</strong>}
      </li>)}
    </ul>}
    {empty && <small>资源链接</small>}
  </div>
}
