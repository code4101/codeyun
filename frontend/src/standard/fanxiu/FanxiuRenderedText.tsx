import React from 'react'
import {
  renderFanxiuPlainRichText,
  renderFanxiuRichText,
  type FanxiuResourceLinkTarget,
} from './resourceRenderer'
import './fanxiuResourcePreview.css'

export function FanxiuRenderedText({ value, linkTargetGroups, tone = 'dark', compact, className }: {
  value: unknown
  linkTargetGroups?: Map<string, FanxiuResourceLinkTarget[]>
  tone?: 'light' | 'dark'
  compact?: boolean
  className?: string
}) {
  const html = linkTargetGroups ? renderFanxiuRichText(value, linkTargetGroups) : renderFanxiuPlainRichText(value)
  return <div
    className={['fanxiu-rendered-text', `tone-${tone}`, compact && 'compact', className].filter(Boolean).join(' ')}
    dangerouslySetInnerHTML={{ __html: html }}
  />
}
