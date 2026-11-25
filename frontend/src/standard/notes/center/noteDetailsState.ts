import type { NoteNode } from '@/api/noteModel'

export interface NoteDetailsSource {
  getNoteId: () => string
  setNoteId: (id: string) => void
  subscribe: (listener: () => void) => () => void
  update?: (note: NoteNode) => void
  remove?: (id: string) => void
  create?: (note: NoteNode) => void
}

interface SelectionPreferences {
  storageKey: string
  storage?: Pick<Storage, 'getItem' | 'setItem'>
}

interface DetailsSnapshot {
  noteId: string
  source?: NoteDetailsSource
}

export function createNoteSelection() {
  let noteId = ''
  const listeners = new Set<() => void>()
  return {
    getNoteId: () => noteId,
    setNoteId(id: string) {
      if (id === noteId) return
      noteId = id
      for (const listener of [...listeners]) listener()
    },
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
  }
}

export function createNoteDetailsState(preferences?: SelectionPreferences) {
  const sources = new Map<string, NoteDetailsSource>()
  const listeners = new Set<() => void>()
  const openListeners = new Set<(exclusive?: boolean) => void>()
  let snapshot: DetailsSnapshot = { noteId: '' }
  let activeTab = ''
  let pendingActivation: string | undefined
  let explicitSelection: NoteDetailsSource | undefined

  function publish() {
    const source = sources.get(activeTab)
    const noteId = source?.getNoteId() ?? ''
    if (snapshot.source === source && snapshot.noteId === noteId) return
    snapshot = { source, noteId }
    for (const listener of [...listeners]) listener()
  }

  function read(): Record<string, string> {
    if (!preferences) return {}
    try {
      const storage = preferences.storage ?? globalThis.localStorage
      const value: unknown = JSON.parse(storage.getItem(preferences.storageKey) || '{}')
      if (!value || typeof value !== 'object' || Array.isArray(value)) return {}
      return Object.fromEntries(Object.entries(value).filter(([, item]) => typeof item === 'string'))
    } catch { return {} }
  }

  function remember(tabId: string, noteId: string) {
    if (!preferences) return
    try {
      const storage = preferences.storage ?? globalThis.localStorage
      storage.setItem(preferences.storageKey, JSON.stringify({ ...read(), [tabId]: noteId }))
    } catch { /* Optional browser storage must not block selection. */ }
  }

  function open(tabId: string, exclusive?: boolean) {
    if (tabId === activeTab) for (const listener of [...openListeners]) listener(exclusive)
  }

  function activate(tabId: string, openSelection = true) {
    if (tabId === activeTab) {
      if (!openSelection) pendingActivation = undefined
      return
    }
    activeTab = tabId
    const source = sources.get(tabId)
    pendingActivation = openSelection && !source ? tabId : undefined
    publish()
    if (openSelection && source?.getNoteId()) open(tabId)
  }

  function register(tabId: string, source: NoteDetailsSource) {
    // Restoring content alone preserves a manually closed tool.
    if (!source.getNoteId()) source.setNoteId(read()[tabId] || '')
    sources.set(tabId, source)
    if (source.getNoteId()) remember(tabId, source.getNoteId())
    const stop = source.subscribe(() => {
      if (sources.get(tabId) !== source) return
      const noteId = source.getNoteId()
      remember(tabId, noteId)
      publish()
      if (noteId && explicitSelection !== source) open(tabId)
    })
    publish()
    if (pendingActivation === tabId && activeTab === tabId) {
      pendingActivation = undefined
      if (source.getNoteId()) open(tabId)
    }
    return () => {
      stop()
      if (sources.get(tabId) === source) { sources.delete(tabId); publish() }
    }
  }

  function select(tabId: string, id: string, additive = false) {
    const source = sources.get(tabId)
    if (tabId !== activeTab || !source) return
    explicitSelection = source
    try { source.setNoteId(id) } finally { explicitSelection = undefined }
    open(tabId, !additive)
  }

  return {
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    onOpen(listener: (exclusive?: boolean) => void) {
      openListeners.add(listener)
      return () => { openListeners.delete(listener) }
    },
    activate, register, open, select,
  }
}

export type NoteDetailsState = ReturnType<typeof createNoteDetailsState>
