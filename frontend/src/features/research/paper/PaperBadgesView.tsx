import React from 'react'
import { citeText, citeTip, paperBadges, type PaperMetrics } from './paperBadges'
import type { PaperVenue } from './paperMeta'
import './paperBadges.css'

export default function PaperBadgesView({ metrics, venue, small, hideVenueBadges }: {
  metrics?: PaperMetrics | null; venue?: PaperVenue | null; small?: boolean; hideVenueBadges?: boolean
}) {
  const citation = citeText(metrics)
  const badges = paperBadges(metrics, venue).filter(badge => !hideVenueBadges || (badge.kind !== 'top' && badge.kind !== 'tier'))
  if (!citation && !badges.length) return null
  return <span className={`pb-badges${small ? ' small' : ''}`}>
    {citation && <a className="pb-cite" href={metrics?.s2 || undefined} target="_blank" rel="noopener"
      title={citeTip(metrics)}>{citation}</a>}
    {badges.map(badge => <span key={badge.label} className={`pb-badge ${badge.kind}`} title={badge.tip}>
      {badge.kind === 'award' && '🏆 '}{badge.label}
    </span>)}
  </span>
}
