import React from 'react'
import { createPortal } from 'react-dom'
import './lingnetSessionDocument.css'

export interface SessionDocumentContext {
  agent?: 'claude' | 'codex'
  cwd?: string
  mode?: 'instructions' | 'memory'
  active: boolean
  detailTarget: HTMLElement | null
  outlineTarget: HTMLElement | null
  leave: React.RefObject<(() => boolean) | null>
}

export function pathContains(root: string, path: string) {
  const normalize = (value: string) => value.replace(/\\/g, '/').replace(/\/$/, '').toLowerCase()
  const base = normalize(root)
  const target = normalize(path)
  return !!base && (target === base || target.startsWith(`${base}/`))
}

export function SessionDocumentDetail({ context, children }: {
  context: SessionDocumentContext | undefined
  children: React.ReactNode
}) {
  if (!context) return children
  return context.detailTarget ? createPortal(
    <div className="lingnet-session-document-detail" hidden={!context.active}>{children}</div>,
    context.detailTarget,
  ) : null
}
