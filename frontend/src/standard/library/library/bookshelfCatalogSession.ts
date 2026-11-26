import { fetchLibraryFolders, fetchPdfBookshelves, fetchPdfDocuments, fetchPdfPagePreview,
  type LibraryFolder, type PdfDocumentSummary, type PdfLibraryBookshelf } from '@/api/pdfDocuments'
import { fetchLinuxDoBooks, type LinuxDoBookSummary } from '@/api/linuxDoBooks'
import { fetchLocalSkillBookCatalog, fetchLocalSkillBookReadingState, type SkillBookCatalog, type SkillBookReadingState } from '@/api/skillBooks'

export const BOOKSHELF_STORAGE_KEY = 'codeyun.pdf-library.bookshelf'

export interface BookshelfResources {
  documents: PdfDocumentSummary[]
  ebooks: LinuxDoBookSummary[]
  folders: LibraryFolder[]
  skill: SkillBookCatalog | null
  skillProgress: SkillBookReadingState | null
}

type Collection = Exclude<keyof BookshelfResources, 'skillProgress'>
const collections: readonly Collection[] = ['documents', 'ebooks', 'folders', 'skill']
const labels: Record<Collection | 'mine' | 'shared', string> = {
  documents: 'PDF', ebooks: '电子书', folders: '资料夹', skill: '技能书', mine: '本人书柜', shared: '共享书柜',
}
type FailureKey = keyof typeof labels

function emptyResources(): BookshelfResources {
  return { documents: [], ebooks: [], folders: [], skill: null, skillProgress: null }
}

function statusOf(error: unknown) {
  return (error as { response?: { status?: number } } | null)?.response?.status
}

function isDenied(error: unknown) {
  const status = statusOf(error)
  return status === 401 || status === 403 || status === 404
}

/** The selected shelf comes from the authorized catalog. Independent content
 * queries publish separately, and late responses cannot change another scope. */
export function createBookshelfCatalogSession(owner: () => number | null, generation: () => number) {
  let snapshot = {
    shelves: [] as PdfLibraryBookshelf[],
    selected: '',
    resources: emptyResources(),
    coverUrls: new Map<number, string>(),
    loadingShelves: true,
    loadingContents: false,
    failures: {} as Partial<Record<FailureKey, true>>,
  }
  const listeners = new Set<() => void>()
  const requests = new Map<Collection, { controller: AbortController; visible: boolean }>()
  const coverRequests = new Map<number, AbortController>()
  let shelfRequest: AbortController | undefined
  let titleRefreshTimer: ReturnType<typeof setTimeout> | undefined
  let disposed = false

  function update(changes: Partial<typeof snapshot>) {
    snapshot = { ...snapshot, ...changes }
    listeners.forEach(listener => listener())
  }

  function replaceResources(changes: Partial<BookshelfResources>) {
    if (disposed) return
    const resources = { ...snapshot.resources, ...changes }
    if (!changes.documents) { update({ resources }); return }
    const ids = new Set(changes.documents.map(document => document.id))
    for (const [id, request] of coverRequests) {
      if (ids.has(id)) continue
      request.abort()
      coverRequests.delete(id)
    }
    const coverUrls = new Map(snapshot.coverUrls)
    for (const [id, url] of coverUrls) {
      if (ids.has(id)) continue
      URL.revokeObjectURL(url)
      coverUrls.delete(id)
    }
    update({ resources, coverUrls: coverUrls.size !== snapshot.coverUrls.size ? coverUrls : snapshot.coverUrls })
    for (const document of changes.documents) {
      if (document.bookshelf_placement?.orientation === 'cover_front') void ensureCover(document.id)
    }
  }

  async function ensureCover(id: number) {
    if (disposed || snapshot.coverUrls.has(id) || coverRequests.has(id) ||
      !snapshot.resources.documents.some(document => document.id === id)) return
    const controller = new AbortController()
    const session = generation()
    const account = owner()
    coverRequests.set(id, controller)
    try {
      const blob = await fetchPdfPagePreview(id, 1, controller.signal)
      if (controller.signal.aborted || session !== generation() || account !== owner() ||
        !snapshot.resources.documents.some(document => document.id === id)) return
      update({ coverUrls: new Map(snapshot.coverUrls).set(id, URL.createObjectURL(blob)) })
    } catch (error) {
      if (!controller.signal.aborted) console.warn('Failed to load PDF cover image:', error)
    } finally {
      if (coverRequests.get(id) === controller) coverRequests.delete(id)
    }
  }

  function updateFailure(key: FailureKey, failed: boolean) {
    if (Boolean(snapshot.failures[key]) === failed) return
    const failures = { ...snapshot.failures }
    if (failed) failures[key] = true
    else delete failures[key]
    update({ failures })
  }

  function updateLoading() {
    const loadingContents = [...requests.values()].some(request => request.visible)
    if (loadingContents !== snapshot.loadingContents) update({ loadingContents })
  }

  function commitResources(changes: Partial<BookshelfResources>) {
    if (disposed) return
    for (const kind of collections) {
      if (!(kind in changes)) continue
      requests.get(kind)?.controller.abort()
      requests.delete(kind)
      updateFailure(kind, false)
    }
    replaceResources(changes)
    updateLoading()
    if (changes.documents) scheduleTitleRefresh()
  }

  function stopContents() {
    clearTimeout(titleRefreshTimer)
    for (const { controller } of requests.values()) controller.abort()
    requests.clear()
    for (const request of coverRequests.values()) request.abort()
    coverRequests.clear()
    for (const url of snapshot.coverUrls.values()) URL.revokeObjectURL(url)
  }

  function setSelection(selected: string, catalog: Partial<Pick<typeof snapshot, 'shelves' | 'loadingShelves' | 'failures'>> = {}) {
    if (selected === snapshot.selected) {
      if (catalog.shelves !== undefined) update(catalog)
      return false
    }
    stopContents()
    const failures: typeof snapshot.failures = {}
    const previous = catalog.failures ?? snapshot.failures
    if (previous.mine) failures.mine = true
    if (previous.shared) failures.shared = true
    update({ ...catalog, selected, failures, resources: emptyResources(), coverUrls: new Map(), loadingContents: Boolean(selected) })
    if (selected) {
      try { localStorage.setItem(`${BOOKSHELF_STORAGE_KEY}.${owner() ?? 'anonymous'}`, selected) } catch { /* Session-only preference. */ }
    }
    return true
  }

  function scheduleTitleRefresh() {
    clearTimeout(titleRefreshTimer)
    if (snapshot.resources.documents.some(document => document.display_title_status === 'pending')) {
      titleRefreshTimer = setTimeout(() => { void refresh('documents', false) }, 4000)
    }
  }

  async function refresh(kind: Collection, visible = true) {
    if (disposed || !snapshot.selected) return
    const id = snapshot.selected
    const account = owner()
    const session = generation()
    const previous = requests.get(kind)
    previous?.controller.abort()
    const controller = new AbortController()
    const { signal } = controller
    requests.set(kind, { controller, visible: visible || Boolean(previous?.visible) })
    const current = () => !signal.aborted && !disposed && snapshot.selected === id && owner() === account && generation() === session
    updateLoading()
    updateFailure(kind, false)
    if (kind === 'documents') clearTimeout(titleRefreshTimer)
    try {
      if (kind === 'documents') {
        const documents = await fetchPdfDocuments(id, signal)
        if (current()) replaceResources({ documents })
      } else if (kind === 'folders') {
        const folders = await fetchLibraryFolders(id, signal)
        if (current()) replaceResources({ folders })
      } else if (kind === 'ebooks') {
        const ebooks = await fetchLinuxDoBooks(id, signal)
        if (current()) replaceResources({ ebooks })
      } else {
        const skill = await fetchLocalSkillBookCatalog(id, signal)
        if (!current()) return
        replaceResources({ skill })
        // Progress is personal and requested only for a skill book visible in this shelf.
        try {
          const skillProgress = await fetchLocalSkillBookReadingState(signal)
          if (current()) replaceResources({ skillProgress })
        } catch (error) {
          if (current()) {
            replaceResources({ skillProgress: null })
            if (!isDenied(error)) console.warn('Failed to load local Skill reading state:', error)
          }
        }
      }
    } catch (error) {
      if (!current()) return
      const absentSkill = kind === 'skill' && statusOf(error) === 404
      if (isDenied(error)) {
        replaceResources(kind === 'skill' ? { skill: null, skillProgress: null } : { [kind]: [] })
      }
      if (!absentSkill) {
        console.warn(`Failed to load bookshelf ${kind}:`, error)
        updateFailure(kind, true)
      }
    } finally {
      if (requests.get(kind)?.controller === controller) {
        requests.delete(kind)
        updateLoading()
        if (current() && kind === 'documents' && !snapshot.failures.documents) scheduleTitleRefresh()
      }
    }
  }

  function refreshContents() {
    return Promise.all(collections.map(kind => refresh(kind)))
  }

  async function reloadShelves() {
    if (disposed) return
    shelfRequest?.abort()
    const controller = new AbortController()
    shelfRequest = controller
    const account = owner()
    const session = generation()
    const { signal } = controller
    if (!snapshot.shelves.length) update({ loadingShelves: true })
    const current = () => !disposed && !signal.aborted && owner() === account && generation() === session
    try {
      const [mine, shared] = await Promise.allSettled([
        fetchPdfBookshelves('mine', signal), fetchPdfBookshelves('shared', signal),
      ])
      if (!current()) return
      const own = mine.status === 'fulfilled' ? mine.value : []
      const others = shared.status === 'fulfilled' ? shared.value : []
      // A refreshed catalog is authoritative for selection, even if only one side succeeds.
      const shelves = [...own, ...others]
      const failures = { ...snapshot.failures }
      if (mine.status === 'rejected') failures.mine = true
      else delete failures.mine
      if (shared.status === 'rejected') failures.shared = true
      else delete failures.shared
      let saved = ''
      try { saved = localStorage.getItem(`${BOOKSHELF_STORAGE_KEY}.${account ?? 'anonymous'}`) ?? '' } catch { /* Preferences unavailable. */ }
      const preferred = snapshot.selected || saved
      const selected = shelves.some(shelf => shelf.id === preferred) ? preferred : shelves[0]?.id ?? ''
      if (setSelection(selected, { shelves, failures, loadingShelves: false })) await refreshContents()
      if (mine.status === 'rejected' && shared.status === 'rejected') throw mine.reason
    } finally {
      if (current() && snapshot.loadingShelves) update({ loadingShelves: false })
    }
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    replaceResources, commitResources, ensureCover,
    replaceShelves(shelves: PdfLibraryBookshelf[]) { if (!disposed) update({ shelves }) },
    removeShelf(id: string) {
      if (disposed) return
      shelfRequest?.abort()
      const shelves = snapshot.shelves.filter(shelf => shelf.id !== id)
      const next = snapshot.selected === id ? shelves[0]?.id ?? '' : snapshot.selected
      if (setSelection(next, { shelves, loadingShelves: false })) void refreshContents()
      // The catalog can supply default shelves after the last owned shelf is deleted.
      void reloadShelves().catch(error => console.warn('Failed to refresh bookshelves after removing a shelf:', error))
    },
    reloadShelves, refresh,
    async refreshFailed() {
      if (snapshot.failures.mine || snapshot.failures.shared) await reloadShelves().catch(() => {})
      await Promise.all(collections.filter(kind => snapshot.failures[kind]).map(kind => refresh(kind)))
    },
    async select(id: string) {
      if (disposed || !snapshot.shelves.some(shelf => shelf.id === id) || !setSelection(id)) return
      await refreshContents()
    },
    dispose() {
      disposed = true
      shelfRequest?.abort()
      stopContents()
      listeners.clear()
    },
  }
}

export function failedBookshelfCollections(failures: Partial<Record<FailureKey, true>>) {
  return (Object.keys(failures) as FailureKey[]).map(key => labels[key])
}
