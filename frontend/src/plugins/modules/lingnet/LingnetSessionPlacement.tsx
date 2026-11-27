import React, { useState } from 'react'
import type { SessionPlacementOption } from '@lingnet/sessionDocumentPanels'
import { AccessDialog } from '@/features/access/components/AccessDialog'
import { useScrollTail } from '@/components/useScrollTail'
import './lingnetFolderDialogs.css'

export default function LingnetSessionPlacement({ options, parent, rootId, close, move }: {
  options: SessionPlacementOption[]; parent: string; rootId: string; close: () => void; move: (parent: string) => void
}) {
  const [selected, setSelected] = useState(parent)
  const [query, setQuery] = useState('')
  const scroll = useScrollTail('y')
  const choices = [{ id: rootId, label: '分组顶层', depth: 0 }, ...options]
  const visible = choices.filter(option => option.label.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase()))
  const valid = choices.some(option => option.id === selected)

  return <AccessDialog title="调整父会话" closeLabel="关闭父会话调整" onClose={close} actions={<>
    <button type="button" className="access-dialog-secondary" onClick={close}>取消</button>
    <button type="button" className="access-dialog-primary" disabled={!valid} onClick={() => move(selected)}>移动</button>
  </>}>
    <input className="lingnet-placement-search" type="search" value={query} aria-label="筛选父会话" placeholder="搜索父会话"
      onChange={event => setQuery(event.currentTarget.value)} />
    <div className="lingnet-directory-scroll" ref={scroll.frame} role="group" aria-label="父会话">
      <div ref={scroll.body} className="lingnet-directory-list">
        {visible.map(option => <button key={option.id} type="button" aria-pressed={selected === option.id}
          style={{ paddingInlineStart: `${8 + Math.min(option.depth, 8) * 12}px` }} onClick={() => setSelected(option.id)}>
          {option.label}
        </button>)}
        {!visible.length && <p>无匹配会话</p>}
      </div>
    </div>
  </AccessDialog>
}
