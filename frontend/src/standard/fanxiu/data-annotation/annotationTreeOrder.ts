export type TreeDropPosition = 'prev' | 'inner' | 'next'

type TreeNode<T> = { id: string; children?: T[] }

function locate<T extends TreeNode<T>>(siblings: T[], id: string): { node: T; siblings: T[]; index: number } | undefined {
  for (const [index, node] of siblings.entries()) {
    if (node.id === id) return { node, siblings, index }
    const child = node.children && locate(node.children, id)
    if (child) return child
  }
}

/** Move the original node and preserve its subtree so the workbench can save its existing draft. */
export function moveAnnotationTreeNode<T extends TreeNode<T>>(
  tree: T[], sourceId: string, targetId: string, position: TreeDropPosition,
) {
  if (sourceId === targetId) return
  const source = locate(tree, sourceId)
  const target = locate(tree, targetId)
  if (!source || !target || (source.node.children && locate(source.node.children, targetId))) return
  if (position === 'inner') {
    if (source.siblings === target.node.children) return
    source.siblings.splice(source.index, 1)
    const children = target.node.children ?? (target.node.children = [])
    children.push(source.node)
    return
  }
  source.siblings.splice(source.index, 1)
  const targetIndex = target.siblings.indexOf(target.node)
  target.siblings.splice(targetIndex + (position === 'next' ? 1 : 0), 0, source.node)
}
