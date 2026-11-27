import React from 'react'
import type { MessageMenuItem, MessageMenuTarget } from '@lingnet/chat/messageMenuProps'
import { LingnetContextMenu } from './LingnetContextMenu'

export default function LingnetMessageMenu({ target, items, close, choose }: {
  target: MessageMenuTarget
  items: MessageMenuItem[]
  close(): void
  choose(command: string): void
}) {
  const label = target.kind === 'message' ? '消息操作' : '图片操作'
  return <LingnetContextMenu target={target} label={label} close={close} portal={target.portal}>{invoke =>
    items.map(item => <li key={item.command} role="none">
      <button type="button" role="menuitem" tabIndex={-1} disabled={item.disabled}
        onClick={() => invoke(() => choose(item.command))}>{item.label}</button>
    </li>)
  }</LingnetContextMenu>
}
