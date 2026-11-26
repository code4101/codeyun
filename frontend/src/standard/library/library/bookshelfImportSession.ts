import {
  fetchLibraryFolders, fetchPdfDocuments, movePdfToBookshelf, updateLibraryBookshelfLayout,
  uploadPdfDocument,
} from '@/api/pdfDocuments'
import { fetchLinuxDoBooks, uploadElectronicBook } from '@/api/linuxDoBooks'
import { fetchLocalSkillBookCatalog } from '@/api/skillBooks'
import type { createBookshelfCatalogSession } from './bookshelfCatalogSession'

import { bookshelfLayoutKey, planShelfPlacement, shelfPlacementItems, type BookshelfDropTarget } from './bookshelfLayout'

type Notice = { kind: 'status' | 'alert'; message: string; shelf: string }

function fileKind(file: File) {
  if (file.type.toLowerCase() === 'application/pdf' || /\.pdf$/i.test(file.name)) return 'pdf'
  return /\.(?:epub|html?|md|markdown|txt)$/i.test(file.name) ? 'ebook' : null
}

async function loadPlacementItems(shelf: string, signal: AbortSignal) {
  const [documents, ebooks, folders, skill] = await Promise.all([
    fetchPdfDocuments(shelf, signal), fetchLinuxDoBooks(shelf, signal), fetchLibraryFolders(shelf, signal),
    fetchLocalSkillBookCatalog(shelf, signal).catch((error: unknown) => {
      if ((error as { response?: { status?: number } } | null)?.response?.status === 404) return null
      throw error
    }),
  ])
  return shelfPlacementItems({ documents, ebooks, folders, skill })
}

export function createBookshelfImportSession(catalog: ReturnType<typeof createBookshelfCatalogSession>, {
  owner, generation, active, settleLayout,
}: {
  owner: () => number | null
  generation: () => number
  active: () => boolean
  settleLayout: () => Promise<unknown>
}) {
  const listeners = new Set<() => void>()
  let snapshot = { shelf: null as string | null, notice: null as Notice | null }
  let request: AbortController | undefined
  let noticeTimer: ReturnType<typeof setTimeout> | undefined
  let disposed = false

  function publish(changes: Partial<typeof snapshot>) {
    snapshot = { ...snapshot, ...changes }
    listeners.forEach(listener => listener())
  }
  function ownsShelf(shelf: string) {
    return catalog.getSnapshot().shelves.some(item => item.id === shelf && item.is_owned)
  }
  function notify(shelf: string, kind: Notice['kind'], message: string) {
    if (disposed || !active() || catalog.getSnapshot().selected !== shelf) return
    clearTimeout(noticeTimer)
    publish({ notice: { shelf, kind, message } })
    noticeTimer = setTimeout(() => publish({ notice: null }), 5000)
  }

  async function run(files: readonly File[], target: BookshelfDropTarget | null) {
    const shelf = catalog.getSnapshot().selected
    const account = owner()
    const session = generation()
    if (disposed || request || !active() || account == null || !files.length) return
    if (!ownsShelf(shelf)) { notify(shelf, 'alert', shelf ? '共享书柜为只读' : '请先选择书柜'); return }
    const imports = files.flatMap(file => {
      const kind = fileKind(file)
      return kind ? [{ file, kind }] : []
    })
    if (!imports.length) { notify(shelf, 'alert', '支持 PDF、EPUB、HTML、Markdown 和 TXT'); return }

    const controller = new AbortController()
    const { signal } = controller
    request = controller
    clearTimeout(noticeTimer)
    publish({ shelf, notice: null })
    const sameAccount = () => owner() === account && generation() === session
    const authorized = () => !signal.aborted && sameAccount() && ownsShelf(shelf)
    const stopCatalog = catalog.subscribe(() => { if (!authorized()) controller.abort() })
    let uploaded = 0
    let failed = files.length - imports.length
    let unplaced = 0
    const keys = new Set<string>()
    try {
      await settleLayout()
      for (const { file, kind } of imports) {
        if (!authorized()) return
        try {
          if (kind === 'pdf') {
            const document = await uploadPdfDocument(file, { signal, sameAccount })
            if (!authorized()) return
            uploaded++
            try {
              await movePdfToBookshelf(document.id, shelf, signal)
              keys.add(bookshelfLayoutKey({ resource_type: 'pdf', resource_id: String(document.id) }))
            } catch (error) {
              if (!authorized()) return
              unplaced++
              console.warn('PDF upload succeeded but bookshelf placement failed:', file.name, error)
            }
          } else {
            const book = await uploadElectronicBook(file, shelf, target?.shelfIndex ?? 0, signal)
            if (!authorized()) return
            uploaded++
            keys.add(bookshelfLayoutKey({ resource_type: 'book_asset', resource_id: book.id }))
          }
        } catch (error) {
          if (!authorized()) return
          failed++
          console.warn('Failed to import book:', file.name, error)
        }
      }
      if (!authorized()) return
      if (!uploaded) { notify(shelf, 'alert', '图书均导入失败'); return }

      let layoutFailed = false
      if (target && keys.size) {
        try {
          const existing = await loadPlacementItems(shelf, signal)
          if (!authorized()) return
          const placement = planShelfPlacement(existing, keys, target)
          if (placement.filter(item => keys.has(bookshelfLayoutKey(item))).length !== keys.size) {
            throw new Error('Imported books are missing from the selected shelf')
          }
          await updateLibraryBookshelfLayout(shelf, placement, signal)
        } catch (error) {
          if (!authorized()) return
          layoutFailed = true
          console.warn('Failed to save the import position:', error)
        }
      }
      if (!authorized()) return

      let refreshFailed = false
      try {
        await catalog.reloadShelves()
        if (authorized() && catalog.getSnapshot().selected === shelf) {
          await Promise.all([
            catalog.refresh('documents'), catalog.refresh('ebooks'), catalog.refresh('folders'), catalog.refresh('skill'),
          ])
        }
      } catch (error) {
        refreshFailed = true
        console.warn('Failed to refresh library after import:', error)
      }
      if (!sameAccount() || signal.aborted) return
      const results = [`已上传 ${uploaded} 本图书`]
      if (unplaced) results.push(`${unplaced} 本暂未放入目标书柜`)
      if (failed) results.push(`${failed} 个文件未导入`)
      if (layoutFailed) results.push('保存落点失败')
      if (refreshFailed) results.push('刷新书柜失败')
      const issue = Boolean(unplaced || failed || layoutFailed || refreshFailed)
      notify(shelf, issue ? 'alert' : 'status', issue ? results.join('，') : `已导入 ${uploaded} 本图书`)
    } catch (error) {
      if (authorized()) {
        console.warn('Could not start book import:', error)
        notify(shelf, 'alert', '无法开始导入，请重试')
      }
    } finally {
      stopCatalog()
      request = undefined
      if (!disposed) publish({ shelf: null })
    }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    run,
    clearNotice() { clearTimeout(noticeTimer); if (snapshot.notice) publish({ notice: null }) },
    dispose() {
      disposed = true
      clearTimeout(noticeTimer)
      request?.abort()
      listeners.clear()
    },
  }
}
