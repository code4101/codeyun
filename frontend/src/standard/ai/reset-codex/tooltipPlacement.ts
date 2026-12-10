export interface TooltipAnchor { left: number; top: number; right: number; bottom: number }
export interface TooltipSize { width: number; height: number }
export interface TooltipViewport { width: number; height: number }
export interface TooltipPosition {
  left: number
  top: number
  side: 'top' | 'bottom'
  arrowLeft: number
}

function clamp(value: number, minimum: number, maximum: number) {
  return Math.min(Math.max(value, minimum), Math.max(minimum, maximum))
}

/** Place a fixed-position tooltip beside its trigger, flipping when the
 *  preferred side lacks room and clamping it inside the viewport. */
export function placeTooltip(anchor: TooltipAnchor, size: TooltipSize,
  viewport: TooltipViewport, gap = 6, padding = 8): TooltipPosition {
  const roomAbove = anchor.top - padding
  const roomBelow = viewport.height - anchor.bottom - padding
  const fitsAbove = roomAbove >= size.height + gap
  const fitsBelow = roomBelow >= size.height + gap
  const side = fitsAbove ? 'top' : fitsBelow ? 'bottom' : roomBelow > roomAbove ? 'bottom' : 'top'
  const preferredTop = side === 'top' ? anchor.top - gap - size.height : anchor.bottom + gap
  const top = clamp(preferredTop, padding, viewport.height - size.height - padding)

  const center = (anchor.left + anchor.right) / 2
  const left = clamp(Math.round(center - size.width / 2), padding,
    Math.round(viewport.width - size.width - padding))
  const arrowLeft = clamp(Math.round(center - left), 12, Math.max(12, Math.round(size.width - 12)))
  return { left, top: Math.round(top), side, arrowLeft }
}
