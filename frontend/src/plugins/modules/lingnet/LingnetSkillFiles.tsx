import React, { useMemo, useState } from 'react'
import { buildTree, DEFAULTS, initialCollapsed, type Tree } from '@lingnet/filetree/tree'

export function LingnetSkillFiles({ names, active, location, link, disabled, select }: {
  names: string[]
  active?: string
  location: string
  link: string
  disabled: boolean
  select: (name: string) => void
}) {
  const tree = useMemo(() => buildTree(names.map(path => ({ path, bytes: 0 }))), [names])
  const [closed, setClosed] = useState(() => initialCollapsed(tree, { ...DEFAULTS, budget: 45, cap: Infinity }))

  function render(node: Tree) {
    const isDirectory = Boolean(node.children)
    const open = isDirectory && !closed.has(node.path)
    return <li key={node.path}>
      <button type="button" className="lingnet-skill-file-row" title={node.path}
        aria-expanded={isDirectory ? open : undefined} aria-current={!isDirectory && node.path === active ? 'true' : undefined}
        disabled={!isDirectory && disabled} onClick={() => {
          if (!isDirectory) { select(node.path); return }
          setClosed(previous => {
            const next = new Set(previous)
            if (!next.delete(node.path)) next.add(node.path)
            return next
          })
        }}>
        {isDirectory && <span aria-hidden="true">{open ? '⌄' : '›'}</span>}{node.name}
      </button>
      {open && <ul>{node.children?.map(render)}</ul>}
    </li>
  }

  return <details className="lingnet-skill-files" open>
    <summary title={link ? `软链接，指向 ${link}` : location}>{link || location}</summary>
    <ul aria-label="技能文件">{tree.children?.map(render)}</ul>
  </details>
}
