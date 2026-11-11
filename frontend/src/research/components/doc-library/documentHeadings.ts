/** 编辑态只扫描 ProseMirror 正文；菜单是其兄弟节点，也可能包含 h1–h6。 */
export function documentHeadings(root: HTMLElement | undefined, selector: string): HTMLElement[] {
  if (!root) return []
  const editor = root.querySelector<HTMLElement>('.ProseMirror')
  return [...(editor ?? root).querySelectorAll<HTMLElement>(selector)]
    .filter(el => !editor || !el.closest('[contenteditable="false"]'))
}
