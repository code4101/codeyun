import type { PdfOutlineEntry } from '@/api/pdfDocuments'

export interface OutlineNode extends PdfOutlineEntry {
  parent: OutlineNode | null
  children: OutlineNode[]
}

export type OutlineDrop = 'before' | 'after' | 'inside'

export function buildPdfOutline(entries: PdfOutlineEntry[]) {
  const roots: OutlineNode[] = []
  const nodes = new Map<string, OutlineNode>()
  const stack: OutlineNode[] = []
  for (const entry of entries) {
    // Normalize legacy levels that skip a parent level.
    const level = Math.min(stack.length, Math.max(0, Number.isInteger(entry.level) ? entry.level : 0))
    stack.length = level
    const parent = stack[level - 1] ?? null
    const node: OutlineNode = { ...entry, level, title: entry.title ?? '', page: entry.page ?? null, parent, children: [] }
    if (parent) parent.children.push(node)
    else roots.push(node)
    stack.push(node)
    nodes.set(node.id, node)
  }
  return { roots, nodes }
}

export function activePdfOutline(entries: PdfOutlineEntry[], page: number) {
  let best: PdfOutlineEntry | undefined
  for (const entry of entries) {
    if (entry.page == null || entry.page > page) continue
    if (!best || best.page == null || entry.page > best.page || (entry.page === best.page && entry.level >= best.level)) best = entry
  }
  return best?.id
}

export function visiblePdfOutline(roots: OutlineNode[], expanded: ReadonlySet<string>, split: number) {
  const rows: Array<{ node: OutlineNode; depth: number; hasChildren: boolean; expanded: boolean }> = []
  function visit(nodes: OutlineNode[], depth: number) {
    if (split && depth >= split - 1) return
    for (const node of nodes) {
      const hasChildren = node.children.length > 0 && (!split || depth < split - 2)
      const open = hasChildren && expanded.has(node.id)
      rows.push({ node, depth, hasChildren, expanded: open })
      if (open) visit(node.children, depth + 1)
    }
  }
  visit(roots, 0)
  return rows
}

export function containsPdfOutlineNode(ancestor: OutlineNode, candidate: OutlineNode) {
  for (let node: OutlineNode | null = candidate; node; node = node.parent) {
    if (node === ancestor) return true
  }
  return false
}

export function pdfOutlineDescendants(node: OutlineNode): number {
  return node.children.reduce((count, child) => count + 1 + pdfOutlineDescendants(child), 0)
}

export type PdfOutlineEdit = { kind: 'add'; entry: PdfOutlineEntry }
  | { kind: 'rename'; id: string; title: string }
  | { kind: 'page'; id: string; page: number }
  | { kind: 'delete'; id: string }
  | { kind: 'move'; id: string; targetId: string; position: OutlineDrop }
  | { kind: 'step'; id: string; direction: 'up' | 'down' | 'left' | 'right' }

export function editPdfOutline(entries: PdfOutlineEntry[], edit: PdfOutlineEdit): PdfOutlineEntry[] | null {
  const { roots, nodes } = buildPdfOutline(entries)
  const siblings = (node: OutlineNode) => node.parent?.children ?? roots
  const node = edit.kind === 'add' ? undefined : nodes.get(edit.id)
  if (edit.kind === 'add') {
    roots.push({ ...edit.entry, parent: null, children: [] })
  } else {
    if (!node) return null
    const list = siblings(node)
    const index = list.indexOf(node)
    switch (edit.kind) {
      case 'rename':
        if (node.title === edit.title) return null
        node.title = edit.title
        break
      case 'page':
        if (node.page === edit.page) return null
        node.page = edit.page
        break
      case 'delete':
        list.splice(index, 1)
        break
      case 'move': {
        const target = nodes.get(edit.targetId)
        if (!target || containsPdfOutlineNode(node, target)) return null
        list.splice(index, 1)
        if (edit.position === 'inside') target.children.push(node)
        else {
          const destination = siblings(target)
          destination.splice(destination.indexOf(target) + Number(edit.position === 'after'), 0, node)
        }
        break
      }
      case 'step': {
        if (edit.direction === 'left') {
          if (!node.parent) return null
          const parents = siblings(node.parent)
          list.splice(index, 1)
          parents.splice(parents.indexOf(node.parent) + 1, 0, node)
        } else if (edit.direction === 'right') {
          if (index === 0) return null
          const previous = list[index - 1]!
          list.splice(index, 1)
          previous.children.push(node)
        } else {
          const destination = index + (edit.direction === 'up' ? -1 : 1)
          if (destination < 0 || destination >= list.length) return null
          list.splice(index, 1)
          list.splice(destination, 0, node)
        }
        break
      }
    }
  }
  const flattened: PdfOutlineEntry[] = []
  function flatten(list: OutlineNode[], level: number) {
    for (const { id, title, page, children } of list) {
      flattened.push({ id, title, page, level })
      flatten(children, level + 1)
    }
  }
  flatten(roots, 0)
  return flattened
}
