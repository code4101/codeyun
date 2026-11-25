import React from 'react'
import type { FanxiuGameRichTextSegment } from '@/api/fanxiu/catalogCommon'
import './fanxiuGameRichText.css'

const hexColor = /^#[0-9a-f]{3,8}$/i

export function FanxiuGameRichText({ text, segments }: { text?: string; segments?: FanxiuGameRichTextSegment[] }) {
  return <span className="fanxiu-game-rich-text">
    {segments?.length ? segments.map(({ text, color, role }, index) => <span key={index}
      data-role={role || undefined} style={hexColor.test(color || '') ? { color } : undefined}>{text}</span>) : text}
  </span>
}
