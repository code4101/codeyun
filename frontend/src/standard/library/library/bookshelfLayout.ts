import type { LibraryBookshelfLayoutItem } from '@/api/pdfDocuments'
import type { BookshelfResources } from './bookshelfCatalogSession'

type Resource = Pick<LibraryBookshelfLayoutItem, 'resource_type' | 'resource_id'>
type Placement = Pick<LibraryBookshelfLayoutItem, 'shelf_index' | 'position_index'> & { folder_id?: string | null }
export type BookshelfDropTarget = { shelfIndex: number; before: string | null }

export const bookshelfLayoutKey = ({ resource_type, resource_id }: Resource) => `${resource_type}:${resource_id}`

export function shelfPlacementItems({ documents, ebooks, folders, skill }: Omit<BookshelfResources, 'skillProgress'>) {
  const items: LibraryBookshelfLayoutItem[] = []
  function add(resource_type: Resource['resource_type'], resource_id: string, placement: Placement | null | undefined) {
    if (!placement || placement.folder_id) return
    items.push({ resource_type, resource_id, shelf_index: placement.shelf_index, position_index: placement.position_index })
  }
  if (skill?.is_owned) add('book_asset', skill.asset_id, skill.bookshelf_placement)
  for (const book of ebooks) add('book_asset', book.id, book.bookshelf_placement)
  for (const folder of folders) add('folder', folder.id, folder)
  for (const book of documents) add('pdf', String(book.id), book.bookshelf_placement)
  return items
}

/** The target row includes hidden books and never includes a folder's contents. */
export function planShelfPlacement(items: LibraryBookshelfLayoutItem[], keys: Set<string>, target: BookshelfDropTarget) {
  const moved = new Map<string, LibraryBookshelfLayoutItem>()
  const row: LibraryBookshelfLayoutItem[] = []
  for (const item of items) {
    const key = bookshelfLayoutKey(item)
    if (keys.has(key)) moved.set(key, item)
    else if (item.shelf_index === target.shelfIndex) row.push(item)
  }
  if (!moved.size) return []
  row.sort((left, right) => left.position_index - right.position_index)
  const before = row.findIndex(item => bookshelfLayoutKey(item) === target.before)
  const arriving = [...keys].flatMap(key => {
    const item = moved.get(key)
    return item ? [item] : []
  })
  row.splice(before < 0 ? row.length : before, 0, ...arriving)
  return row.map((item, position_index) => ({ ...item, shelf_index: target.shelfIndex, position_index }))
}

export function projectShelfPlacement(resources: BookshelfResources, layout: LibraryBookshelfLayoutItem[]) {
  const positions = new Map(layout.map(item => [bookshelfLayoutKey(item), item]))
  function placed<T extends Placement>(placement: T, key: string): T {
    const item = positions.get(key)
    return item ? { ...placement, shelf_index: item.shelf_index, position_index: item.position_index } : placement
  }
  const changes: Partial<BookshelfResources> = {}
  const documents = resources.documents.map(book => book.bookshelf_placement && positions.has(`pdf:${book.id}`)
    ? { ...book, bookshelf_placement: placed(book.bookshelf_placement, `pdf:${book.id}`) } : book)
  if (documents.some((book, index) => book !== resources.documents[index])) changes.documents = documents
  const ebooks = resources.ebooks.map(book => positions.has(`book_asset:${book.id}`)
    ? { ...book, bookshelf_placement: placed(book.bookshelf_placement, `book_asset:${book.id}`) } : book)
  if (ebooks.some((book, index) => book !== resources.ebooks[index])) changes.ebooks = ebooks
  const folders = resources.folders.map(folder => placed(folder, `folder:${folder.id}`))
  if (folders.some((folder, index) => folder !== resources.folders[index])) changes.folders = folders
  const skill = resources.skill
  if (skill && positions.has(`book_asset:${skill.asset_id}`)) {
    changes.skill = { ...skill, bookshelf_placement: placed(skill.bookshelf_placement, `book_asset:${skill.asset_id}`) }
  }
  return changes
}
