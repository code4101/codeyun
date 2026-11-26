import { createPdfBookshelf, updateLibraryFolder, updatePdfBookshelf, updatePdfDocumentMetadata,
  type PdfDocumentSummary } from '@/api/pdfDocuments'
import { updateLinuxDoBookMetadata, updateLinuxDoBookPlacement } from '@/api/linuxDoBooks'
import { updateLocalSkillBookMetadata } from '@/api/skillBooks'
import type { BookshelfDialogModel } from './BookshelfDialogs'
import type { createBookshelfCatalogSession } from './bookshelfCatalogSession'
import { collectionDialog, type CollectionCommand, type CollectionView } from './bookshelfCollectionActions'

type Command =
  | CollectionCommand | { kind: 'create-shelf' }
  | { kind: 'pdf-metadata'; id: number }
  | { kind: 'folder-settings' | 'shelf-settings' | 'ebook-metadata' | 'reading-settings' | 'skill-metadata'; id: string }

type Ticket = {
  command: Command
  shelf: string
  account: number
  generation: number
  busy: boolean
  error: string
}

export function canEditPdfMetadata(book: PdfDocumentSummary) {
  return book.access?.role === 'editor' || book.access?.role === 'manager'
}

/** Owns editor state and binds each request to the account and shelf that opened it. */
export function createBookshelfEditor(catalog: ReturnType<typeof createBookshelfCatalogSession>, {
  owner, generation, settleLayout, collection,
}: {
  owner: () => number | null
  generation: () => number
  settleLayout: () => Promise<unknown>
  collection: CollectionView
}) {
  const listeners = new Set<() => void>()
  let snapshot = { dialog: null as BookshelfDialogModel | null, notice: '' }
  let editing: Ticket | null = null
  let noticeTimer: ReturnType<typeof setTimeout> | undefined
  let disposed = false
  let selected = catalog.getSnapshot().selected

  function sameAccount(ticket: Ticket) {
    return !disposed && owner() === ticket.account && generation() === ticket.generation
  }

  function inScope(ticket: Ticket) {
    return sameAccount(ticket) && catalog.getSnapshot().selected === ticket.shelf
  }

  function publish(notice = snapshot.notice) {
    const dialog = editing ? currentDialog(editing) : null
    if (!dialog && !editing?.busy) editing = null
    if (dialog === snapshot.dialog && notice === snapshot.notice) return
    snapshot = { dialog, notice }
    listeners.forEach(listener => listener())
  }

  function dismiss() {
    clearTimeout(noticeTimer)
    editing = null
    publish('')
  }

  const stopCatalog = catalog.subscribe(() => {
    const next = catalog.getSnapshot().selected
    if (selected !== next) {
      selected = next
      dismiss()
    } else if (editing) publish()
  })

  async function save(ticket: Ticket, fallback: string, success: string, action: () => Promise<void>, keepOpen = false) {
    if (editing !== ticket || ticket.busy || !currentDialog(ticket)) return
    ticket.busy = true
    ticket.error = ''
    publish()
    try {
      await action()
      if (editing !== ticket || !inScope(ticket)) return
      if (keepOpen) ticket.busy = false
      else editing = null
      publish(success)
      clearTimeout(noticeTimer)
      if (success) noticeTimer = setTimeout(() => publish(''), 3500)
    } catch (error) {
      if (editing !== ticket || !inScope(ticket)) return
      const status = (error as { response?: { status?: number } } | null)?.response?.status
      const permission = ticket.command.kind === 'create-shelf' || ticket.command.kind.endsWith('-settings') ||
        ticket.command.kind.endsWith('-metadata') ? '没有权限保存此项' : '没有权限执行此操作'
      ticket.error = status === 401 || status === 403 ? permission : fallback
      ticket.busy = false
      publish()
      console.warn('Failed to update bookshelf:', error)
    }
  }

  function currentDialog(ticket: Ticket): BookshelfDialogModel | null {
    if (!inScope(ticket)) return null
    const { command, busy, error } = ticket
    const { shelves, selected, resources } = catalog.getSnapshot()
    const owned = shelves.some(shelf => shelf.id === selected && shelf.is_owned)
    const fields = { busy, error, onClose: dismiss }
    const kind = command.kind
    switch (kind) {
      case 'delete-pdf': case 'copy-pdf': case 'delete-ebook': case 'delete-skill':
      case 'delete-shelf': case 'leave-shelf': case 'folder': case 'create-folder':
        return collectionDialog(command, { catalog, account: ticket.account, view: collection, controls: fields,
          sameAccount: () => sameAccount(ticket), inScope: () => inScope(ticket),
          submit: (fallback, success, action, keepOpen) => { void save(ticket, fallback, success, action, keepOpen) },
        })
    }
    if (kind === 'create-shelf') return { kind, ...fields, save: name => {
      name = name.trim()
      if (name) void save(ticket, '新建失败，请检查书柜名称是否重复', `已新建书柜“${name}”`, async () => {
        const shelf = await createPdfBookshelf(name)
        if (!sameAccount(ticket)) return
        const current = catalog.getSnapshot().shelves.filter(item => item.id !== shelf.id)
        catalog.replaceShelves([...current.filter(item => item.is_owned), shelf, ...current.filter(item => !item.is_owned)])
      })
    } }
    if (kind === 'shelf-settings') {
      const shelf = shelves.find(item => item.id === command.id && item.is_owned)
      if (!shelf) return null
      return { kind, ...fields, shelf, save: settings => {
        const name = settings.name.trim()
        if (name) void save(ticket, '保存失败，请检查书柜名称是否重复', '书柜设置已保存', async () => {
          const updated = await updatePdfBookshelf(shelf.id, { name, logical_page_target_characters: settings.pageTarget,
            article_reading_mode: settings.readingMode })
          if (sameAccount(ticket)) catalog.replaceShelves(catalog.getSnapshot().shelves.map(item =>
            item.id === updated.id && item.is_owned ? updated : item))
        })
      } }
    }
    if (kind === 'pdf-metadata') {
      const book = resources.documents.find(item => item.id === command.id)
      if (!book || !canEditPdfMetadata(book)) return null
      return { kind, ...fields, book, save: values => {
        const displayTitle = values.title.trim()
        if (displayTitle) void save(ticket, '保存图书元数据失败', '图书元数据已保存', async () => {
          const updated = await updatePdfDocumentMetadata(book.id, {
            display_title: displayTitle, display_author: values.author.trim(), start_date: values.startDate.trim(),
            display_subtitle: values.subtitle.trim(), display_translator: values.translator.trim(),
            display_edition: values.edition.trim(), display_volume: values.volume.trim(),
            source_display_name: values.filename.trim() || null, description: values.description.trim(),
            tags: values.tags.split(/[，,]/).map(tag => tag.trim()).filter(Boolean), cover_color_override: values.color.trim() || null,
          })
          if (inScope(ticket)) catalog.commitResources({ documents: catalog.getSnapshot().resources.documents.map(item =>
            item.id === updated.id && canEditPdfMetadata(item) ? { ...updated, access: item.access,
              bookshelf_placement: item.bookshelf_placement, my_state: item.my_state } : item) })
        })
      } }
    }
    if (kind === 'skill-metadata') {
      const book = resources.skill
      if (!book?.is_owned || book.asset_id !== command.id) return null
      return { kind, ...fields, book, save: (format, date) => {
        void save(ticket, '保存动态书本元数据失败', '动态书本元数据已保存', async () => {
          const updated = await updateLocalSkillBookMetadata({ page_format: format, start_date: date.trim() })
          const current = catalog.getSnapshot().resources.skill
          if (!inScope(ticket) || !current?.is_owned || current.asset_id !== book.asset_id) return
          catalog.commitResources({ skill: { ...updated, bookshelf_placement: current.bookshelf_placement } })
          void catalog.refresh('skill', false)
        })
      } }
    }
    if (!owned) return null
    if (kind === 'folder-settings') {
      const folder = resources.folders.find(item => item.id === command.id)
      if (!folder) return null
      return { kind, ...fields, folder, save: settings => {
        const name = settings.name.trim()
        if (name) void save(ticket, '保存资料夹失败', '', async () => {
          const updated = await updateLibraryFolder(folder.id, {
            name, color_override: settings.color.trim() || null, min_thickness_mm: settings.minThickness ?? null,
            fixed_thickness_mm: settings.fixedThickness ?? null,
          })
          if (inScope(ticket)) catalog.commitResources({ folders: catalog.getSnapshot().resources.folders.map(item =>
            item.id === updated.id ? { ...item, name: updated.name, color_override: updated.color_override,
              min_thickness_mm: updated.min_thickness_mm, fixed_thickness_mm: updated.fixed_thickness_mm } : item) })
        })
      } }
    }
    const book = resources.ebooks.find(item => item.id === command.id)
    if (!book) return null
    if (kind === 'ebook-metadata') return { kind, ...fields, book, save: values => {
      const title = values.title.trim()
      if (title) void save(ticket, '保存动态书本元数据失败', '动态书本元数据已保存', async () => {
        const updated = await updateLinuxDoBookMetadata(book.id, {
          title, author: values.author.trim(), start_date: values.startDate.trim(), cover_color: values.color || '#294f6d',
        })
        if (inScope(ticket)) catalog.commitResources({ ebooks: catalog.getSnapshot().resources.ebooks.map(item =>
          item.id === updated.id ? { ...updated, bookshelf_placement: item.bookshelf_placement, reading_state: item.reading_state } : item) })
      })
    } }
    return { kind, ...fields, title: book.title, mode: book.bookshelf_placement.article_reading_mode ?? 'inherit', save: mode => {
      void save(ticket, '保存图书阅读方式失败', '图书阅读方式已保存', async () => {
        await settleLayout()
        const current = catalog.getSnapshot().resources.ebooks.find(item => item.id === book.id)
        if (editing !== ticket || !current || !currentDialog(ticket)) return
        const placement = await updateLinuxDoBookPlacement(book.id, { ...current.bookshelf_placement,
          article_reading_mode: mode === 'inherit' ? null : mode })
        if (inScope(ticket)) catalog.commitResources({ ebooks: catalog.getSnapshot().resources.ebooks.map(item =>
          item.id === book.id ? { ...item, bookshelf_placement: { ...item.bookshelf_placement,
            article_reading_mode: placement.article_reading_mode } } : item) })
      })
    } }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    open(command: Command) {
      const account = owner()
      if (disposed || editing?.busy || account == null) return
      clearTimeout(noticeTimer)
      editing = { command, account, generation: generation(), shelf: catalog.getSnapshot().selected, busy: false, error: '' }
      publish('')
    },
    dismiss,
    dispose() {
      disposed = true
      stopCatalog()
      dismiss()
      listeners.clear()
    },
  }
}
