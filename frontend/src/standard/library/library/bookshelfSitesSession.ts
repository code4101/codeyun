import { loadCommonSiteLogoBlob, loadCommonSites, saveCommonSites, type CommonSite } from './commonSites'
import type { WallSitePosition } from './bookshelfWallLayout'
import type { createBookshelfWallSession } from './bookshelfWallSession'

type SiteEditor = {
  key: number
  scope: string
  site: Omit<CommonSite, 'id'>
} & ({ kind: 'edit'; id: string } | { kind: 'create'; position: WallSitePosition })

export function wallSiteLogoSize(site: CommonSite) {
  return Math.min(96, Math.max(24, Number(site.logo_size) || 46))
}

function origin(url: string) {
  try { return new URL(url).origin } catch { return url }
}

/** Owns the browser's shared website list, object URLs and the shelf-scoped edit session. */
export function createBookshelfSitesSession(wall: ReturnType<typeof createBookshelfWallSession>) {
  const listeners = new Set<() => void>()
  const pending = new Map<string, { url: string }>()
  let state = { sites: [] as CommonSite[], icons: {} as Record<string, string>, editor: null as SiteEditor | null }
  let disposed = false
  let revision = 0

  function update(changes: Partial<typeof state>) {
    if (disposed) return
    state = { ...state, ...changes }
    listeners.forEach(listener => listener())
  }

  function setIcon(id: string, blob?: Blob) {
    const previous = state.icons[id]
    if (!previous && !blob) return
    const icons = { ...state.icons }
    if (blob) icons[id] = URL.createObjectURL(blob)
    else delete icons[id]
    update({ icons })
    if (previous) URL.revokeObjectURL(previous)
  }

  async function loadIcon(site: CommonSite) {
    if (pending.get(site.id)?.url === site.url) return
    const request = { url: site.url }
    pending.set(site.id, request)
    try {
      const blob = await loadCommonSiteLogoBlob(request.url)
      if (pending.get(site.id) === request && !disposed) setIcon(site.id, blob)
    } catch (error) {
      if (pending.get(site.id) === request && !disposed) console.warn('Failed to load bookshelf website logo:', error)
    } finally {
      if (pending.get(site.id) === request) pending.delete(site.id)
    }
  }

  function replaceSites(sites: CommonSite[]) {
    const next = new Map(sites.map(site => [site.id, site.url]))
    for (const site of state.sites) {
      const nextUrl = next.get(site.id)
      if (nextUrl === site.url) continue
      pending.delete(site.id)
      if (!nextUrl || origin(nextUrl) !== origin(site.url)) setIcon(site.id)
    }
    update({ sites })
  }

  function reload() {
    if (disposed) return
    try {
      replaceSites(loadCommonSites())
      for (const site of state.sites) if (!state.icons[site.id]) void loadIcon(site)
    } catch (error) {
      console.warn('Failed to load bookshelf websites:', error)
    }
  }

  function beginEdit(scope: string, id: string) {
    const site = state.sites.find(site => site.id === id)
    if (!site || disposed || !wall.canEdit(scope)) return
    const { title, url, description } = site
    update({ editor: { kind: 'edit', id, key: ++revision, scope,
      site: { title, url, description, logo_size: wallSiteLogoSize(site) } } })
  }

  function beginCreate(scope: string, position: WallSitePosition) {
    if (disposed || !wall.canEdit(scope)) return
    update({ editor: { kind: 'create', position, key: ++revision, scope,
      site: { title: '', url: '', logo_size: 46 } } })
  }

  function dismiss(key?: number) {
    if (state.editor && (key === undefined || state.editor.key === key)) update({ editor: null })
  }

  function save(editor: SiteEditor, values: Omit<CommonSite, 'id'>, blob?: Blob) {
    if (disposed || editor !== state.editor || !wall.canEdit(editor.scope)) return '书柜已切换或无法编辑'
    const id = editor.kind === 'edit' ? editor.id : typeof crypto.randomUUID === 'function'
      ? 'site-' + crypto.randomUUID() : 'site-' + Date.now() + '-' + Math.random().toString(36).slice(2, 8)
    if (editor.kind === 'edit' && !state.sites.some(site => site.id === id)) return '网站链接已移除'
    const site = { id, ...values }
    const sites = editor.kind === 'edit'
      ? state.sites.map(item => item.id === id ? site : item) : [...state.sites, site]
    try { saveCommonSites(sites) } catch { return '无法保存网站链接' }
    replaceSites(sites)
    if (editor.kind === 'create') wall.commit(editor.scope, { [id]: editor.position })
    dismiss(editor.key)
    if (blob) {
      pending.delete(id)
      setIcon(id, blob)
    } else {
      void loadIcon(site)
    }
  }

  function syncWeekly(issue: number, shelfIndex: number) {
    if (disposed || !Number.isInteger(issue) || issue < 1) return
    const id = 'ruanyf-weekly-latest'
    const url = 'https://github.com/ruanyf/weekly/blob/master/docs/issue-' + issue + '.md'
    const existing = state.sites.find(site => site.id === id)
    if (!existing || existing.url !== url) {
      const site = existing ? { ...existing, url } : { id, title: 'Weekly', url, description: '科技爱好者周刊最新一期', logo_size: 46 }
      const sites = existing ? state.sites.map(item => item.id === id ? site : item) : [...state.sites, site]
      try { saveCommonSites(sites) } catch { /* The updated link can still be used in the live catalog. */ }
      replaceSites(sites)
      void loadIcon(site)
    }
    wall.placeWeekly(wall.getSnapshot().scope, id, shelfIndex)
  }

  return {
    getSnapshot: () => state,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    reload, syncWeekly, beginEdit, beginCreate, dismiss, save,
    removeIcon(id: string, url: string) {
      if (!disposed && state.icons[id] === url) setIcon(id)
    },
    dispose() {
      disposed = true
      pending.clear()
      listeners.clear()
      for (const url of Object.values(state.icons)) URL.revokeObjectURL(url)
    },
  }
}
