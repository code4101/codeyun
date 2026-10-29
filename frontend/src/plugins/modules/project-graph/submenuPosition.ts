/** Fixed position of a submenu next to its anchor item: to the left by default
 * (the gallery panel sits at the right edge), flipped right when there is no
 * room, and kept inside the viewport vertically. */
export type Box = { left: number; right: number; top: number; bottom: number }
export function submenuPosition(anchor: Box, size: { width: number; height: number }, viewport: { width: number; height: number }, gap = 2, margin = 4) {
  let left = anchor.left - size.width - gap
  if (left < margin) left = Math.min(anchor.right + gap, viewport.width - size.width - margin)
  const top = Math.max(margin, Math.min(anchor.top, viewport.height - size.height - margin))
  return { left: Math.max(margin, left), top }
}
