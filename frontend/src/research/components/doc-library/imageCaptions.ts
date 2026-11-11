interface ImageTree { type: string; title?: string | null; children?: ImageTree[] }

/** Markdown 无图片说明时 title 是 null，Milkdown 图片块的 caption 却要求 string。 */
export function normalizeImageCaptions(node: ImageTree): void {
  if ((node.type === 'image' || node.type === 'image-block') && node.title == null) node.title = ''
  node.children?.forEach(normalizeImageCaptions)
}
