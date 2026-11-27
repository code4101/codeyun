import { useLayoutEffect, type RefObject } from 'react'
import { createPopper, type Placement, type PositioningStrategy } from '@popperjs/core'

/** An open native dialog paints in the top layer and inerts body-level portals. */
export function conversationPopoverTarget(anchor: HTMLElement | null) {
  return anchor?.closest('dialog[open]') ?? document.body
}

/** Use the same placement and overflow settings as the original conversation popovers. */
export function useConversationPopover(open: boolean, anchorRef: RefObject<HTMLElement | null>,
  surfaceRef: RefObject<HTMLElement | null>, placement: Placement, arrowRef?: RefObject<HTMLElement | null>, strategy?: PositioningStrategy) {
  useLayoutEffect(() => {
    const anchor = anchorRef.current
    const surface = surfaceRef.current
    if (!open || !anchor || !surface) return
    const popper = createPopper(anchor, surface, {
      placement,
      ...(strategy ? { strategy } : {}),
      modifiers: [
        { name: 'offset', options: { offset: [0, arrowRef ? 12 : 6] } },
        { name: 'flip', options: { padding: 5 } },
        { name: 'arrow', enabled: !!arrowRef, options: { element: arrowRef?.current, padding: 5 } },
      ],
    })
    const observer = new ResizeObserver(() => { void popper.update() })
    observer.observe(anchor)
    observer.observe(surface)
    return () => { observer.disconnect(); popper.destroy() }
  }, [open, anchorRef, surfaceRef, arrowRef, placement, strategy])
}
