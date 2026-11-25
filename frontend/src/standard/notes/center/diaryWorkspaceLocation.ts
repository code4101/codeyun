import { noteWorkspaceStorageKey, type NoteWorkspaceState } from '@/features/notes/noteWorkspaceTabs'
import type { RouteNavigation } from '@/router/reactRoute'

function singleParameter(url: URL, key: string) {
  const values = url.searchParams.getAll(key)
  return values.length === 1 ? values[0] : undefined
}

/** Workspace navigation consumes incoming URLs and writes only the active view. */
export function connectDiaryWorkspaceLocation(workspace: NoteWorkspaceState,
  navigation: Pick<RouteNavigation, 'replace' | 'replaceCurrent'>, owner: string, initialPath: string, origin: string,
) {
  let path = initialPath
  let lastAppliedPath: string | undefined
  let applying = false

  function replace(source: URL, graphLink = false) {
    const from = path
    const target = `${source.pathname}${source.search}${source.hash}`
    if (target === from) return
    path = target
    if (graphLink && navigation.replaceCurrent) navigation.replaceCurrent(from, target)
    else navigation.replace(target)
  }

  function syncActive(source = new URL(path, origin), graphLink = false) {
    const active = workspace.getSnapshot().activeTabId
    if (!graphLink && singleParameter(source, 'tab') === (active || undefined)
      && source.searchParams.getAll('tab').length < 2) return
    if (active) source.searchParams.set('tab', active)
    else source.searchParams.delete('tab')
    replace(source, graphLink)
  }

  function setPath(next: string) {
    if (next === lastAppliedPath) return
    lastAppliedPath = next
    path = next
    const source = new URL(next, origin)
    const tab = singleParameter(source, 'tab')
    const note = singleParameter(source, 'graphNote')
    const mode = singleParameter(source, 'graphMode')
    const linked = Boolean(note && /^\d+$/.test(note) && (mode === 'planetary' || mode === 'satellite'))
    applying = true
    try {
      workspace.restore(noteWorkspaceStorageKey(owner), tab)
      if (linked && note && (mode === 'planetary' || mode === 'satellite')) {
        workspace.open({
          id: `planet-${note}-${mode}`, label: mode === 'planetary' ? '行星图' : '卫星图',
          type: 'planet', data: { noteId: note, mode }, closable: true,
        })
        source.searchParams.delete('graphNote')
        source.searchParams.delete('graphMode')
      } else if (tab) {
        workspace.activate(tab)
      }
    } finally { applying = false }
    if (linked || tab !== (workspace.getSnapshot().activeTabId || undefined)
      || source.searchParams.getAll('tab').length > 1) syncActive(source, linked)
  }

  const dispose = workspace.subscribe(() => { if (!applying) syncActive() })
  setPath(initialPath)
  return { getPath: () => path, setPath, dispose }
}
