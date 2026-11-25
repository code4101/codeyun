import { useEffect, useLayoutEffect, useRef, type RefObject } from 'react'
import type Sortable from 'sortablejs'
import type { WechatBotRow } from '@/api/wechatBots'
import type { LayoutItem } from './layout'

type Item = LayoutItem<WechatBotRow>
type GroupDrop = { group: string; after: boolean }

export function useBotOrder(table: RefObject<HTMLTableSectionElement | null>, state: {
  items: Item[]; disabled: boolean; onDrag: (dragging: boolean) => void
  moveRow: (from: number, to: number) => void
  moveGroup: (group: string, target: GroupDrop) => void
}) {
  const latest = useRef(state)
  const instance = useRef<Sortable | null>(null)
  useLayoutEffect(() => {
    latest.current = state
    instance.current?.option('disabled', state.disabled)
  }, [state])

  useEffect(() => {
    if (!table.current) return
    const node = table.current
    let disposed = false
    let target: GroupDrop | null = null
    const itemOf = (element: HTMLElement) => latest.current.items[Number(element.dataset.botIndex)]
    void import('sortablejs').then(({ default: SortableCtor }) => {
      if (disposed) return
      instance.current = SortableCtor.create(node, {
        handle: '.wb-grip',
        draggable: 'tr[data-bot-index]',
        animation: 150,
        disabled: latest.current.disabled,
        onStart: () => { target = null; latest.current.onDrag(true) },
        onMove: event => {
          if (latest.current.disabled) return false
          const dragged = itemOf(event.dragged)
          const related = itemOf(event.related)
          if (!dragged || !related) return false
          if (!dragged.header) return true
          if (!related.header || !related.group) return false
          target = { group: related.group, after: Boolean(event.willInsertAfter) }
          return true
        },
        onEnd: ({ item, from, oldIndex, newIndex }) => {
          // Sortable moved real DOM nodes. Restore them before React reconciles keyed rows.
          if (oldIndex != null && newIndex !== oldIndex && item.parentElement === from) {
            item.remove()
            from.insertBefore(item, from.children[oldIndex] ?? null)
          }
          latest.current.onDrag(false)
          if (disposed || latest.current.disabled || oldIndex == null || newIndex == null || newIndex === oldIndex) return
          const dragged = latest.current.items[oldIndex]
          if (dragged?.header) {
            if (target && dragged.group !== target.group) latest.current.moveGroup(dragged.group, target)
          } else if (dragged) latest.current.moveRow(oldIndex, newIndex)
        },
      })
    }).catch(() => {
      // Settings remain editable even if the optional drag bundle fails to load.
    })
    return () => {
      disposed = true
      instance.current?.destroy()
      instance.current = null
    }
  }, [table])
}
