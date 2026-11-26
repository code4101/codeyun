import { copyPdfToOwnLibrary, createLibraryFolder, deleteLibraryFolder, deletePdfBookshelf, deletePdfDocument,
  leaveSharedPdfBookshelf, movePdfToLibraryFolder, removePdfDocumentFromMyLibrary, type PdfDocumentSummary } from '@/api/pdfDocuments'
import { deleteLinuxDoBook } from '@/api/linuxDoBooks'
import { deleteLocalSkillBook, updateLocalSkillBookPlacement } from '@/api/skillBooks'
import type { BookshelfDialogModel } from './BookshelfDialogs'
import type { createBookshelfCatalogSession } from './bookshelfCatalogSession'

export type CollectionCommand =
  | { kind: 'delete-pdf' | 'copy-pdf'; id: number }
  | { kind: 'delete-ebook' | 'delete-skill' | 'delete-shelf' | 'leave-shelf' | 'folder'; id: string }
  | { kind: 'create-folder'; level: number }

export function canCopyShelfPdf(book: PdfDocumentSummary) {
  return book.access?.capabilities?.can_copy_to_library === true
}

export type CollectionView = {
  isAdmin: () => boolean
  visiblePdf: (book: PdfDocumentSummary) => boolean
  openPdf: (book: PdfDocumentSummary, event: MouseEvent) => void
  openSkill: () => void
}

type Context = {
  catalog: ReturnType<typeof createBookshelfCatalogSession>
  account: number
  view: CollectionView
  controls: { busy: boolean; error: string; onClose: () => void }
  sameAccount: () => boolean
  inScope: () => boolean
  submit: (message: string, success: string, action: () => Promise<void>, keepOpen?: boolean) => void
}

export function collectionDialog(command: CollectionCommand, {
  catalog, account, view, controls, sameAccount, inScope, submit,
}: Context): BookshelfDialogModel | null {
  const { shelves, selected, resources } = catalog.getSnapshot()
  const active = shelves.find(shelf => shelf.id === selected)
  const owned = Boolean(active?.is_owned)
  const snapshot = () => catalog.getSnapshot().resources
  function refreshShelves() {
    if (sameAccount()) void catalog.reloadShelves().catch(error => console.warn('Failed to refresh bookshelves:', error))
  }
  function refreshFolders() {
    if (inScope()) void catalog.refresh('folders', false)
  }
  function confirm(title: string, description: string, caption: string, onConfirm: () => void): BookshelfDialogModel {
    return { kind: 'confirm-collection', ...controls, title, description, caption, confirm: onConfirm }
  }

  switch (command.kind) {
    case 'delete-shelf':
    case 'leave-shelf': {
      const shelf = shelves.find(item => item.id === command.id)
      const leaving = command.kind === 'leave-shelf'
      if (!shelf || (leaving ? shelf.is_owned : !shelf.is_owned || shelf.book_count !== 0 || shelf.folder_count !== 0)) return null
      return leaving
        ? confirm('退出共享', `不再查看 ${shelf.owner_username} 分享的“${shelf.name}”？`, '退出', () => {
          submit('退出共享书柜失败', '已退出共享书柜', async () => {
            await leaveSharedPdfBookshelf(shelf.id)
            if (sameAccount()) catalog.removeShelf(shelf.id)
          })
        })
        : confirm('删除书柜', `确定删除空书柜“${shelf.name}”？`, '删除', () => {
          submit('删除失败，只能删除空书柜', '书柜已删除', async () => {
            await deletePdfBookshelf(shelf.id)
            if (sameAccount()) catalog.removeShelf(shelf.id)
          })
        })
    }
    case 'copy-pdf': {
      const book = resources.documents.find(item => item.id === command.id)
      const targets = shelves.filter(item => item.is_owned)
      if (owned || !book || !canCopyShelfPdf(book) || !targets.length) return null
      return { kind: 'copy', ...controls, shelves: targets, save: (target, notes) => {
        if (!catalog.getSnapshot().shelves.some(item => item.id === target && item.is_owned)) return
        submit('复制图书失败', '已复制到自己的书柜，笔记与原书互不影响', async () => {
          await copyPdfToOwnLibrary(book.id, { target_bookshelf_id: target, shelf_index: 0,
            include_notes: notes, include_reading_progress: false })
          refreshShelves()
          if (sameAccount() && catalog.getSnapshot().selected === target) void catalog.refresh('documents', false)
        })
      } }
    }
    case 'delete-pdf': {
      const book = resources.documents.find(item => item.id === command.id)
      if (!active?.is_owned || !book?.bookshelf_placement) return null
      const id = book.id
      const canDeleteOriginal = book.owner_user_id === account || view.isAdmin()
      function remove(original: boolean) {
        submit(original ? '删除图书原文件失败' : '删除图书引用失败',
          original ? '图书原文件已删除' : '图书引用已删除', async () => {
            if (original) await deletePdfDocument(id)
            else await removePdfDocumentFromMyLibrary(id)
            if (inScope()) {
              catalog.commitResources({ documents: snapshot().documents.filter(item => item.id !== id) })
              refreshFolders()
            }
            refreshShelves()
          })
      }
      return { kind: 'delete', ...controls, title: book.display_title, shelf: active.name, canDeleteOriginal,
        removeReference: () => remove(false), removeOriginal: () => {
          const current = snapshot().documents.find(item => item.id === book.id)
          if (current && (current.owner_user_id === account || view.isAdmin())) remove(true)
        } }
    }
    case 'delete-ebook': {
      const book = resources.ebooks.find(item => item.id === command.id)
      if (!owned || !book) return null
      return confirm('删除图书', `确定删除《${book.title}》？阅读进度及已导入的图书内容也会删除。`, '删除', () => {
        submit('删除图书失败', '图书已删除', async () => {
          await deleteLinuxDoBook(book.id)
          if (inScope()) {
            catalog.commitResources({ ebooks: snapshot().ebooks.filter(item => item.id !== book.id) })
            refreshFolders()
          }
          refreshShelves()
        })
      })
    }
    case 'delete-skill': {
      const book = resources.skill
      if (!book?.is_owned || book.asset_id !== command.id) return null
      return confirm('删除图书', `确定从图书馆删除《${book.title}》？本地 Skill 文件会保留。`, '删除', () => {
        submit('删除图书失败', '图书已删除', async () => {
          await deleteLocalSkillBook()
          if (inScope() && snapshot().skill?.asset_id === book.asset_id) {
            catalog.commitResources({ skill: null, skillProgress: null })
            refreshFolders()
          }
          refreshShelves()
        })
      })
    }
    case 'create-folder':
      if (!owned) return null
      return { kind: 'create-folder', ...controls, save: name => {
        const value = name.trim()
        if (!value) return
        submit('新建资料夹失败', '', async () => {
          const folder = await createLibraryFolder(selected, value, command.level)
          if (inScope()) catalog.commitResources({ folders: [...snapshot().folders.filter(item => item.id !== folder.id), folder] })
          refreshShelves()
        })
      } }
    case 'folder': {
      const folder = resources.folders.find(item => item.id === command.id)
      if (!folder) return null
      const id = folder.id
      const items: Extract<BookshelfDialogModel, { kind: 'folder' }>['items'] = resources.documents
        .filter(book => book.bookshelf_placement?.folder_id === id && view.visiblePdf(book))
        .map(book => ({
          id: `pdf-${book.id}`, title: book.display_title, open: event => view.openPdf(book, event),
          takeOut: owned ? () => submit('取出图书失败', '', async () => {
            if (snapshot().documents.find(item => item.id === book.id)?.bookshelf_placement?.folder_id !== id) return
            const placement = await movePdfToLibraryFolder(book.id, null, folder.shelf_index)
            if (!inScope()) return
            catalog.commitResources({ documents: snapshot().documents.map(item =>
              item.id === book.id ? { ...item, bookshelf_placement: placement } : item) })
            refreshFolders()
          }, true) : undefined,
        }))
      const skill = resources.skill
      if (skill?.bookshelf_placement.folder_id === id) items.unshift({
        id: 'skill', title: skill.title, open: view.openSkill,
        takeOut: owned && skill.is_owned ? () => submit('取出技能书失败', '', async () => {
          const current = snapshot().skill
          if (!current?.is_owned || current.asset_id !== skill.asset_id || current.bookshelf_placement.folder_id !== id) return
          const placement = await updateLocalSkillBookPlacement({ bookshelf_id: selected,
            shelf_index: folder.shelf_index, position_index: folder.position_index + 1,
            orientation: current.bookshelf_placement.orientation, folder_id: null })
          const latest = snapshot().skill
          if (!inScope() || !latest || latest.asset_id !== skill.asset_id) return
          catalog.commitResources({ skill: { ...latest, bookshelf_placement: placement } })
          refreshFolders()
        }, true) : undefined,
      })
      return { kind: 'folder', ...controls, name: folder.name, items,
        remove: owned && folder.member_count === 0 ? () => {
          if (snapshot().folders.find(item => item.id === id)?.member_count !== 0) return
          submit('删除资料夹失败', '', async () => {
            await deleteLibraryFolder(id)
            if (inScope()) catalog.commitResources({ folders: snapshot().folders.filter(item => item.id !== id) })
            refreshShelves()
          })
        } : undefined }
    }
  }
}
