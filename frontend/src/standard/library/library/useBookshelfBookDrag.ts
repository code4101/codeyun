import { useLayoutEffect, useRef, useState, type RefObject } from 'react'
import type { BookshelfBook, createBookshelfLayoutSession } from './bookshelfLayoutSession'
import type { BookshelfDropTarget } from './bookshelfLayout'

export type DraggableBookshelfBook = BookshelfBook & { layoutKey: string; groupKey: string }

type Drop = BookshelfDropTarget & { folderId?: string; overPdf: boolean }
type Drag = { key: string; x: number; y: number; drop: Drop | null }

function resolveDrop(surface: HTMLElement, event: PointerEvent, book: DraggableBookshelfBook): Drop | null {
  const hit = surface.ownerDocument.elementFromPoint(event.clientX, event.clientY)
  const row = hit?.closest<HTMLElement>('.bookshelf-row')
  if (!row || !surface.contains(row)) return null
  const shelfIndex = Number(row.dataset.shelfIndex)
  const folderId = hit?.closest<HTMLElement>('.library-folder')?.dataset.folderId
  const hitPdf = hit?.closest<HTMLElement>('[data-pdf-id]')?.dataset.pdfId
  const overPdf = hitPdf !== undefined && (book.kind !== 'pdf' || hitPdf !== String(book.id))
  if (book.kind === 'pdf') {
    const group = hit?.closest<HTMLElement>('.book-group')
    const before = overPdf ? 'pdf:' + hitPdf
      : group?.dataset.groupKey === book.groupKey ? null : group?.dataset.layoutKey ?? null
    return { shelfIndex, before, folderId, overPdf }
  }
  const groups = row.querySelectorAll<HTMLElement>('.book-group')
  const nextGroup = Array.from(groups).find(group => {
    if (group.dataset.groupKey === book.groupKey) return false
    const rect = group.getBoundingClientRect()
    return event.clientX < rect.left + rect.width / 2
  })
  return { shelfIndex, before: nextGroup?.dataset.layoutKey ?? null, folderId, overPdf: book.kind === 'skill' && overPdf }
}

/** Owns the pointer gesture while the gallery is showing the same writable shelf. */
export function useBookshelfBookDrag({
  surface, shelf, enabled, layout, nearEdge,
}: {
  surface: RefObject<HTMLDivElement | null>
  shelf: string
  enabled: boolean
  layout: ReturnType<typeof createBookshelfLayoutSession>
  nearEdge: (event: PointerEvent) => void
}) {
  const [drag, setDrag] = useState<Drag | null>(null)
  const gesture = useRef<AbortController | null>(null)
  const suppressClick = useRef(false)
  const clickReset = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)

  useLayoutEffect(() => {
    setDrag(null)
    return () => {
      gesture.current?.abort()
      gesture.current = null
      clearTimeout(clickReset.current)
      suppressClick.current = false
    }
  }, [shelf, enabled, layout])

  function start(event: PointerEvent, book: DraggableBookshelfBook) {
    const element = surface.current
    if (!enabled || !element || event.button !== 0 || !event.isPrimary || gesture.current) return
    const { pointerId, clientX, clientY } = event
    const controller = new AbortController()
    gesture.current = controller
    const { signal } = controller
    let moved = false

    function finish() {
      controller.abort()
      gesture.current = null
      setDrag(null)
    }

    window.addEventListener('pointermove', move => {
      if (move.pointerId !== pointerId) return
      const x = move.clientX - clientX
      const y = move.clientY - clientY
      if (!moved && Math.hypot(x, y) < 6) return
      moved = true
      move.preventDefault()
      nearEdge(move)
      setDrag({ key: book.layoutKey, x, y, drop: resolveDrop(element, move, book) })
    }, { signal, passive: false })
    window.addEventListener('pointerup', up => {
      if (up.pointerId !== pointerId || up.button !== 0) return
      finish()
      if (!moved) return
      up.preventDefault()
      suppressClick.current = true
      clearTimeout(clickReset.current)
      clickReset.current = setTimeout(() => { suppressClick.current = false }, 0)
      const target = resolveDrop(element, up, book)
      if (target?.folderId) layout.moveToFolder(book, target.folderId, shelf)
      else if (target) layout.moveToRow(book.layoutKey, target, shelf)
    }, { signal })
    window.addEventListener('pointercancel', cancel => {
      if (cancel.pointerId === pointerId) finish()
    }, { signal })
    window.addEventListener('blur', finish, { signal })
    if (book.kind === 'pdf') {
      window.addEventListener('contextmenu', context => {
        if (!moved) return
        context.preventDefault()
        context.stopPropagation()
        layout.rotate(book, shelf)
      }, { signal, capture: true })
    }
  }

  return { drag: enabled ? drag : null, start, suppressClick }
}
