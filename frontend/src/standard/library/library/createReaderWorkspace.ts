import api from '@/api'
import { createWorkbenchDockState } from '@/components/docking/workbenchDockState'
import type { AccountSession } from '@/features/account/accountSession'
import { pdfDockTools } from './readerDockTools'
import { applyLocalWorkspaceCommand, readerTabKey, restoreReaderWorkspace, type ReaderTab, type ReaderWorkspaceState,
  type WorkspaceCommand } from './readerWorkspaceState'

type FunctionalTabs = { shelfOpen: boolean; shelfActive: boolean; settingsOpen: boolean; settingsActive: boolean }
type StoredWorkspace = Partial<ReaderWorkspaceState & FunctionalTabs> & { version?: number }
type Owner = number | 'pending' | 'guest'
type Snapshot = Readonly<FunctionalTabs & { owner: Owner; state: ReaderWorkspaceState }>

/** The account owns the workspace snapshot and its dock. Mounted readers only declare supported tools. */
export function createReaderWorkspace(account: Pick<AccountSession, 'getSnapshot' | 'subscribe'>) {
  const dock = createWorkbenchDockState(null, pdfDockTools)
  const listeners = new Set<() => void>()
  const currentOwner = (): Owner => {
    const { token, user } = account.getSnapshot()
    return token ? user?.id ?? 'pending' : 'guest'
  }
  const storageKey = (owner: Owner) => `codeyun.reader-workspace:${owner}`
  let pending: WorkspaceCommand[] = []
  let generation = 0
  let libraryEntered = false
  let restoring = false
  let snapshot = restore(currentOwner())

  function restore(owner: Owner): Snapshot {
    let saved: StoredWorkspace | undefined
    try {
      const value: unknown = owner !== 'pending' ? JSON.parse(localStorage.getItem(storageKey(owner)) || 'null') : null
      if (value && typeof value === 'object' && (value as StoredWorkspace).version === 1) saved = value as StoredWorkspace
    } catch { /* Ignore unusable local storage. */ }
    const state = restoreReaderWorkspace(saved)
    dock.restore(state.layout)
    state.layout = dock.getSnapshot().layout
    const shelfOpen = saved?.shelfOpen === true
    const shelfActive = shelfOpen && saved?.shelfActive === true
    const settingsOpen = saved?.settingsOpen === true
    const settingsActive = !shelfActive && settingsOpen && saved?.settingsActive === true
    return { owner, state, shelfOpen, shelfActive, settingsOpen, settingsActive }
  }

  function commit(next: Snapshot) {
    snapshot = next
    const { owner, state, ...functionalTabs } = next
    if (owner !== 'pending') {
      try { localStorage.setItem(storageKey(owner), JSON.stringify({ version: 1, ...state, ...functionalTabs })) }
      catch { /* Keep the active workspace usable without storage. */ }
    }
    for (const listener of [...listeners]) listener()
  }

  function openShelf() { commit({ ...snapshot, shelfOpen: true, shelfActive: true, settingsActive: false }) }
  function enterLibrary() {
    libraryEntered = true
    if (snapshot.owner !== 'pending' && !snapshot.state.tabs.length && !snapshot.settingsActive) openShelf()
    else if (!snapshot.shelfOpen) commit({ ...snapshot, shelfOpen: true })
  }
  function openSettings() { commit({ ...snapshot, settingsOpen: true, settingsActive: true, shelfActive: false }) }
  function apply(present: Snapshot, operation: WorkspaceCommand): Snapshot {
    const state = applyLocalWorkspaceCommand(present.state, operation)
    const opensDocument = operation.action === 'open' || operation.action === 'activate'
    return { ...present, state,
      shelfActive: present.shelfOpen && (!state.tabs.length || (present.shelfActive && !opensDocument)),
      settingsActive: !opensDocument && present.settingsActive,
    }
  }
  function command(operation: WorkspaceCommand) {
    if (snapshot.owner === 'pending') pending.push(operation)
    commit(apply(snapshot, operation))
    return Promise.resolve()
  }
  function activateTab(key: string) {
    if (key === 'view:bookshelf') openShelf()
    else if (key === 'view:settings') openSettings()
    else return command({ action: 'activate', key })
    return Promise.resolve()
  }
  function closeTab(key: string) {
    if (key === 'view:bookshelf') commit({ ...snapshot, shelfOpen: false, shelfActive: false })
    else if (key === 'view:settings') commit({ ...snapshot, settingsOpen: false, settingsActive: false })
    else return command({ action: 'close', key })
    return Promise.resolve()
  }

  async function identify(tab: ReaderTab) {
    const key = readerTabKey(tab)
    const current = snapshot.state.tabs.find(item => readerTabKey(item) === key)
    if (!current || current.publicId || snapshot.owner === 'pending') return
    const epoch = generation
    try {
      const { data } = await api.post<ReaderTab>('/reader-workspace/resources', { kind: tab.kind, id: tab.id })
      if (epoch !== generation || !data.publicId || !snapshot.state.tabs.some(item => readerTabKey(item) === key)) return
      const tabs = snapshot.state.tabs.map(item => readerTabKey(item) === key ? { ...item, publicId: data.publicId } : item)
      commit({ ...snapshot, state: { ...snapshot.state, tabs } })
    } catch { /* A saved local tab can resolve its resource ID on the next open. */ }
  }

  function open(tab: ReaderTab) {
    void command({ action: 'open', tab })
    return identify(tab)
  }

  const stopDock = dock.subscribe(() => {
    const { layout } = dock.getSnapshot()
    if (!restoring && layout !== snapshot.state.layout) commit({ ...snapshot, state: { ...snapshot.state, layout } })
  })
  const stopAccount = account.subscribe(() => {
    const owner = currentOwner()
    if (owner === snapshot.owner) return
    generation++
    const { owner: previous, state: _state, ...functionalTabs } = snapshot
    const queued = previous === 'pending' && typeof owner === 'number' ? pending : []
    pending = []
    restoring = true
    let next = restore(owner)
    restoring = false
    if (previous === 'pending' && typeof owner === 'number') {
      next = queued.reduce(apply, next)
      if (queued.length || functionalTabs.shelfOpen || functionalTabs.settingsOpen) next = { ...next, ...functionalTabs }
    }
    if (libraryEntered) {
      const openShelf = owner !== 'pending' && !next.state.tabs.length && !next.settingsActive
      next = { ...next, shelfOpen: true, shelfActive: next.shelfActive || openShelf }
    }
    commit(next)
    for (const operation of queued) if (operation.action === 'open' && operation.tab) void identify(operation.tab)
  })

  return {
    dock, getSnapshot: () => snapshot,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    open, command, enterLibrary, openShelf, openSettings, activateTab, closeTab,
    dispose() { generation++; stopAccount(); stopDock(); listeners.clear() },
  }
}

export type ReaderWorkspaceController = ReturnType<typeof createReaderWorkspace>
