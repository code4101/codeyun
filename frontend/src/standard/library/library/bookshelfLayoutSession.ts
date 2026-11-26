import {
  movePdfToLibraryFolder, updateLibraryBookshelfLayout, updatePdfBookshelfLayout,
  type PdfBookshelfOrientation, type PdfBookshelfPlacement,
} from '@/api/pdfDocuments'
import { updateLinuxDoBookPlacement } from '@/api/linuxDoBooks'
import { updateLocalSkillBookPlacement } from '@/api/skillBooks'
import type { createBookshelfCatalogSession } from './bookshelfCatalogSession'
import { bookshelfLayoutKey, planShelfPlacement, projectShelfPlacement, shelfPlacementItems, type BookshelfDropTarget } from './bookshelfLayout'

const orientation: Record<PdfBookshelfOrientation, PdfBookshelfOrientation> = {
  spine_vertical: 'spine_horizontal', spine_horizontal: 'cover_front', cover_front: 'spine_vertical',
}
const kinds = ['documents', 'ebooks', 'folders', 'skill'] as const
export type BookshelfBook = { kind: 'pdf'; id: number } | { kind: 'ebook' | 'skill'; id: string }
type Scope = { shelf: string; signal: AbortSignal; current: () => boolean }

/** Serializes layout commands and resolves their inputs against the latest shelf data. */
export function createBookshelfLayoutSession(catalog: ReturnType<typeof createBookshelfCatalogSession>, {
  owner, generation,
}: {
  owner: () => number | null
  generation: () => number
}) {
  const listeners = new Set<() => void>()
  let notice: { shelf: string; message: string } | null = null
  let timer: ReturnType<typeof setTimeout> | undefined
  let tail = Promise.resolve()
  let request: AbortController | undefined
  let disposed = false
  const resources = () => catalog.getSnapshot().resources

  function alert(value: typeof notice) {
    if (notice === value) return
    notice = value
    clearTimeout(timer)
    listeners.forEach(listener => listener())
    if (notice) timer = setTimeout(() => alert(null), 4000)
  }

  function enqueue(action: (scope: Scope) => Promise<void>, expectedShelf?: string) {
    const shelf = catalog.getSnapshot().selected
    if (expectedShelf !== undefined && shelf !== expectedShelf) return
    const account = owner()
    const session = generation()
    const owns = () => catalog.getSnapshot().shelves.some(item => item.id === shelf && item.is_owned)
    const current = () => !disposed && owner() === account && generation() === session &&
      catalog.getSnapshot().selected === shelf && owns()
    if (account == null || !current()) return
    tail = tail.then(async () => {
      if (!current()) return
      const controller = new AbortController()
      request = controller
      try {
        await action({ shelf, signal: controller.signal, current })
      } catch (error) {
        if (!current()) return
        console.warn('Failed to save bookshelf layout:', error)
        alert({ shelf, message: '保存书柜位置失败，正在重新读取布局' })
        await Promise.all(kinds.map(kind => catalog.refresh(kind, false)))
      } finally {
        request = undefined
      }
    })
  }

  function patchPdf(id: number, placement: PdfBookshelfPlacement) {
    catalog.commitResources({ documents: resources().documents.map(item =>
      item.id === id ? { ...item, bookshelf_placement: placement } : item) })
  }

  function moveToRow(key: string, target: BookshelfDropTarget, expectedShelf?: string) {
    if (target.before === key || !Number.isInteger(target.shelfIndex) || target.shelfIndex < 0) return
    enqueue(async ({ shelf, signal, current }) => {
      const state = catalog.getSnapshot()
      // Renumbering a row requires every top-level collection in that shelf.
      if (state.loadingContents || kinds.some(kind => state.failures[kind])) {
        alert({ shelf, message: '请先读取完整书柜，再调整书层布局' })
        return
      }
      const existing = shelfPlacementItems(state.resources)
      const next = planShelfPlacement(existing, new Set([key]), target)
      if (!next.length) return
      const touched = new Set(next.map(bookshelfLayoutKey))
      const previous = existing.filter(item => touched.has(bookshelfLayoutKey(item)))
      catalog.commitResources(projectShelfPlacement(resources(), next))
      try {
        const saved = await updateLibraryBookshelfLayout(shelf, next, signal)
        if (current()) catalog.commitResources(projectShelfPlacement(resources(), saved))
      } catch (error) {
        if (current()) catalog.commitResources(projectShelfPlacement(resources(), previous))
        throw error
      }
    }, expectedShelf)
  }

  function updateBook(book: BookshelfBook, folderId?: string, expectedShelf?: string) {
    enqueue(async ({ shelf, signal, current }) => {
      const folder = folderId ? resources().folders.find(item => item.id === folderId) : undefined
      if (folderId && !folder) return
      if (book.kind === 'pdf') {
        const previous = resources().documents.find(item => item.id === book.id)?.bookshelf_placement
        if (!previous) return
        if (folder) {
          const saved = await movePdfToLibraryFolder(book.id, folder.id, folder.shelf_index, signal)
          if (current()) patchPdf(book.id, saved)
        } else {
          const next = { ...previous, orientation: orientation[previous.orientation] }
          patchPdf(book.id, next)
          try {
            const [saved] = await updatePdfBookshelfLayout([next], signal)
            if (saved && current()) patchPdf(book.id, saved)
          } catch (error) {
            if (current()) patchPdf(book.id, previous)
            throw error
          }
        }
      } else if (book.kind === 'ebook') {
        const item = resources().ebooks.find(item => item.id === book.id)
        if (!item) return
        const previous = item.bookshelf_placement
        const saved = await updateLinuxDoBookPlacement(book.id, folder
          ? { ...previous, bookshelf_id: shelf, shelf_index: folder.shelf_index, position_index: folder.position_index, folder_id: folder.id }
          : { ...previous, orientation: orientation[previous.orientation] }, signal)
        if (current()) catalog.commitResources({ ebooks: resources().ebooks.map(entry =>
          entry.id === book.id ? { ...entry, bookshelf_placement: saved } : entry) })
      } else {
        const skill = resources().skill
        if (!skill?.is_owned || skill.asset_id !== book.id) return
        const previous = skill.bookshelf_placement
        const saved = await updateLocalSkillBookPlacement({
          bookshelf_id: folder ? shelf : previous.bookshelf_id,
          shelf_index: folder?.shelf_index ?? previous.shelf_index,
          position_index: folder?.position_index ?? previous.position_index,
          folder_id: folder?.id ?? previous.folder_id ?? null,
          orientation: folder ? previous.orientation : orientation[previous.orientation],
        }, signal)
        const latest = resources().skill
        if (current() && latest?.asset_id === book.id) catalog.commitResources({ skill: { ...latest, bookshelf_placement: saved } })
      }
      if (folder && current()) await catalog.refresh('folders', false)
    }, expectedShelf)
  }

  return {
    getSnapshot: () => notice,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    settle: () => tail,
    moveToRow, moveToFolder: (book: BookshelfBook, folder: string, shelf?: string) => updateBook(book, folder, shelf),
    rotate: (book: BookshelfBook, shelf?: string) => updateBook(book, undefined, shelf),
    clearNotice: () => alert(null),
    dispose() {
      disposed = true
      clearTimeout(timer)
      request?.abort()
      listeners.clear()
    },
  }
}
