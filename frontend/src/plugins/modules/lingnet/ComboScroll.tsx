import React from 'react'
import { useScrollTail } from '@/components/useScrollTail'

export function ComboScroll({ axis = 'y', className, label, children }: {
  axis?: 'x' | 'y'; className?: string; label?: string; children: React.ReactNode
}) {
  const { frame, body } = useScrollTail(axis, '--combo-tail')
  return <div ref={frame} className={`combo-overflow ${className ?? ''}`} data-axis={axis}
    tabIndex={label ? 0 : undefined} role={label ? 'region' : undefined} aria-label={label}>
    <div ref={body} className="combo-overflow-body">{children}</div>
  </div>
}
