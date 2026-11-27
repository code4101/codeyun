import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import type Sortable from 'sortablejs'

/** Undo Sortable's DOM move before applying the controlled array order. */
export function useControlledSortable(list: RefObject<HTMLDivElement | null>, enabled: boolean,
  draggable: string, move: (from: number, to: number) => void, ghostClass?: string, handle = '.sortable-order-handle') {
  const latest = useRef(move)
  useLayoutEffect(() => { latest.current = move })
  useEffect(() => {
    const element = list.current
    if (!enabled || !element) return
    let active = true
    let sortable: Sortable | undefined
    void import('sortablejs').then(({ default: SortableList }) => {
      if (!active) return
      sortable = SortableList.create(element, {
        draggable, handle, animation: 150, ghostClass,
        onEnd({ oldIndex: from, newIndex: to }) {
          if (from === undefined || to === undefined || from === to) return
          const moved = element.children[to]
          if (!moved) return
          element.insertBefore(moved, element.children[from + (from > to ? 1 : 0)] ?? null)
          latest.current(from, to)
        },
      })
    }).catch(() => { /* Keyboard reordering remains available. */ })
    return () => { active = false; sortable?.destroy() }
  }, [enabled, list, draggable, ghostClass, handle])
}
