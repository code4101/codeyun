import React, { useRef, useState, type DragEvent, type ReactNode } from 'react'
import type { FeatureAccessContextSubject, FeatureAccessTreeItem } from '@/api/access'
import { canDropDirectory, directoryDropPosition, type DirectoryDrop } from '@/features/access/directoryDrag'
import { isPermissionViewState, permissionStateOptions, resolvePermissionState, type PermissionViewState } from '@/features/access/permissionState'

function sourceLabel(item: FeatureAccessTreeItem, subject: FeatureAccessContextSubject) {
  if (item.source === 'ancestor_denied') return '受上级关闭影响'
  if (item.source === 'superuser' || (item.local_decision === 'inherit' && subject.is_superuser)) return '超管默认允许'
  if (item.local_decision === 'inherit') return subject.kind === 'anonymous' ? '使用注册表默认' : '继承游客'
  if (item.local_decision === 'hidden') return '本节点隐藏'
  return item.local_decision === 'allow' ? '本节点允许' : '本节点禁用'
}

export function PermissionRows({ filtered, nodes, collapsed, mismatched, subject, busy, toggleFolder, saveDecision, moveDirectory }: {
  filtered: FeatureAccessTreeItem[]; nodes: ReadonlyMap<string, FeatureAccessTreeItem>; collapsed: ReadonlySet<string>
  mismatched: ReadonlySet<string>; subject: FeatureAccessContextSubject; busy: boolean; toggleFolder: (key: string) => void
  saveDecision: (key: string, decision: PermissionViewState, applyToDescendants?: boolean) => void
  moveDirectory: (drop: DirectoryDrop) => void
}) {
  const sourceKey = useRef<string | null>(null)
  const [hover, setHover] = useState<DirectoryDrop | null>(null)

  function clearDrag() {
    sourceKey.current = null
    setHover(null)
  }

  function getDrop(event: DragEvent<HTMLTableRowElement>, target: FeatureAccessTreeItem) {
    const source = sourceKey.current ? nodes.get(sourceKey.current) : undefined
    if (!source || busy) return null
    const { top, height } = event.currentTarget.getBoundingClientRect()
    const position = directoryDropPosition((event.clientY - top) / height, target)
    return canDropDirectory(source, target, position) ? { key: source.key, targetKey: target.key, position } : null
  }

  function row(item: FeatureAccessTreeItem, depth: number): ReactNode {
    const state = resolvePermissionState(item)
    const expanded = !collapsed.has(item.key)
    const drop = hover?.targetKey === item.key ? hover.position : undefined
    return <React.Fragment key={item.key}>
      <tr data-directory-key={item.key} data-drop={drop}
        onDragOver={event => {
          const candidate = getDrop(event, item)
          if (candidate) {
            event.preventDefault()
            event.dataTransfer.dropEffect = 'move'
          }
          setHover(previous => previous?.targetKey === candidate?.targetKey && previous?.position === candidate?.position ? previous : candidate)
        }}
        onDragLeave={event => {
          if (event.relatedTarget instanceof Node && event.currentTarget.contains(event.relatedTarget)) return
          setHover(previous => previous?.targetKey === item.key ? null : previous)
        }}
        onDrop={event => {
          const candidate = getDrop(event, item)
          if (!candidate) return
          event.preventDefault()
          clearDrag()
          moveDirectory(candidate)
        }}>
        <td>
          <div className="admin-permission-label" style={{ paddingInlineStart: Math.min(depth, 24) * 16 }}>
            <span className="admin-directory-handle" title="拖动调整全局目录" aria-label={`拖动 ${item.title}`} draggable={!busy}
              onDragStart={event => {
                if (busy) { event.preventDefault(); return }
                sourceKey.current = item.key
                event.dataTransfer.effectAllowed = 'move'
                event.dataTransfer.setData('text/plain', item.key)
              }} onDragEnd={clearDrag}>⠿</span>
            {item.children.length ? <button type="button" className="admin-directory-toggle" aria-expanded={expanded}
              aria-label={`${expanded ? '收起' : '展开'}${item.title}`} onClick={() => toggleFolder(item.key)}>
              {expanded ? '⌄' : '›'}
            </button> : <span className="admin-directory-toggle" aria-hidden="true" />}
            <span title={sourceLabel(item, subject)}>{item.title}</span>
            {drop && <small>{drop === 'inside' ? '移入' : drop === 'before' ? '放在前面' : '放在后面'}</small>}
          </div>
        </td>
        <td>
          <select value={state} data-permission-state={state} aria-label={`${item.title}的权限`} disabled={busy}
            onChange={event => {
              const value = event.currentTarget.value as PermissionViewState
              if (isPermissionViewState(value)) saveDecision(item.key, value)
            }}>
            {permissionStateOptions.map(option => <option key={option.value} value={option.value}
              data-permission-state={option.value}>{option.label}</option>)}
          </select>
        </td>
        <td>{mismatched.has(item.key) && <button type="button" disabled={busy}
          onClick={() => saveDecision(item.key, state, true)}>应用到子节点</button>}</td>
      </tr>
      {expanded && item.children.map(child => row(child, depth + 1))}
    </React.Fragment>
  }

  return <table className="admin-account-table admin-permission-table" aria-label="功能权限目录">
    <thead><tr><th scope="col">功能</th><th scope="col">权限</th><th scope="col">批量设置</th></tr></thead>
    <tbody>{filtered.map(item => row(item, 0))}</tbody>
  </table>
}
