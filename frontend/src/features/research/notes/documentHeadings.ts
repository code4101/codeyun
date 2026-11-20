/** 编辑态只扫描正文里的标题，排除工具栏和浮层。 */
export function documentHeadings(root: HTMLElement | undefined, selector: string): HTMLElement[] {
  if (!root) return []
  const editor = root.closest<HTMLElement>('[data-slate-editor]') ?? root.querySelector<HTMLElement>('[data-slate-editor], .ProseMirror')
  return [...(editor ?? root).querySelectorAll<HTMLElement>(selector)]
    .filter(el => !editor || !el.closest('[contenteditable="false"]'))
}
