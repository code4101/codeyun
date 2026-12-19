import type { WorkspaceMenuItem } from '@/components/editor-workspace/workspaceMenu'
import type { GraphStorage, GraphNodeDetails, GraphDocument } from './storage'
import { nodeBodyState } from './documentRefs'
import { graphFileName } from './fileName'
import { createDocumentSync } from './documentSync'
import { getGraphClipboard, setGraphClipboard } from './graphClipboard'
import { isTransientError } from './transientError'
import type { GallerySnapshot, GalleryCommand, GalleryCanvasDrag, GalleryDrop } from './gallery'
import { createUuid } from '@/utils/randomId'

export interface GraphCanvasOptions {
  documentId: string
  title: string
  storage: GraphStorage
  active?: boolean
  detailsActive?: boolean
  detailsTarget?: string
  galleryActive?: boolean
  sharedToolbar?: boolean
  viewStateKey?: string
}

interface GraphCanvasEvents {
  gallery: [GallerySnapshot]
  galleryDrag: [GalleryCanvasDrag]
  galleryDrop: [GalleryDrop]
  status: [string]
  error: [string]
  errorCleared: [string]
  loadFailed: []
  saved: [{ revision: number; updatedAt?: number }]
  focus: []
  hints: [{ keys: string[]; items: { displayKey: string; title: string }[]; page: string }]
  mode: [{ mode: string; readOnly: boolean; color: number[] }]
  auxiliary: [{ tabs: { id: string; title: string }[]; active: string }]
  menu: [WorkspaceMenuItem[]]
  command: [string]
  details: [GraphNodeDetails | null]
}
export const graphCanvasEvents = [
  'gallery', 'galleryDrag', 'galleryDrop', 'status', 'error', 'errorCleared', 'loadFailed', 'saved', 'focus',
  'hints', 'mode', 'auxiliary', 'menu', 'command', 'details',
] as const satisfies readonly (keyof GraphCanvasEvents)[]
type Emit = <Event extends keyof GraphCanvasEvents>(event: Event, ...args: GraphCanvasEvents[Event]) => void
export type GraphCanvasEventMap = { [Event in keyof GraphCanvasEvents]?: (...args: GraphCanvasEvents[Event]) => void }

/** One iframe, document identity and revision queue for the lifetime of a mounted graph. */
export function createGraphCanvasController(initial: GraphCanvasOptions, emit: Emit) {
  const session = createUuid()
  const channel = 'codeyun.project-graph'
  const listeners = new Set<() => void>()
  let props = initial
  let frame: HTMLIFrameElement | undefined
  let presented = false

  function hostTheme() {
    const style = getComputedStyle(frame ?? document.documentElement)
    const color = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
    return {
      background: color('--reader-content', color('--el-bg-color', '#ffffff')),
      panel: color('--reader-panel', color('--el-fill-color-light', '#f5f7fa')),
      text: color('--reader-text', color('--el-text-color-primary', '#303133')),
      border: color('--reader-border', color('--el-border-color-light', '#e4e7ed')),
      accent: color('--reader-active-text', color('--el-color-primary', '#409eff')),
      dark: !!frame?.closest('.is-reader-theme-dark, .dark'),
    }
  }
  let themeObserver: MutationObserver | undefined
  function syncTheme() {
    frame?.contentWindow?.postMessage({ channel, version: 1, session, type: 'theme', payload: hostTheme() }, location.origin)
  }
  let readOnly = false
  let ready = false
  let initializing = false
  let booted = false
  let closed = false
  let failed = false
  let presentTimer: ReturnType<typeof setTimeout> | undefined
  // Background polling is retried by the next tick: a backend restart's gateway 502s stay
  // silent, only an outage longer than PULL_OUTAGE_MS is shown, and it clears on recovery.
  const PULL_OUTAGE_MS = 30000
  let pullFailingSince = 0, pullErrorShown = ''
  // Saves, remote probes and accepts are serialized on the host's revision/base.
  const sync = createDocumentSync(props.storage, props.documentId, () => props.title)
  // Start the file download while the editor bundle boots instead of after it.
  // It is single-use and short-lived so a reopened/stale read is never reused.
  let preload: { at: number; result: Promise<Awaited<ReturnType<GraphStorage['read']>>> } | undefined
  const PRELOAD_MAX_AGE = 60000
  // This user's last server copy (IndexedDB). Used when the network read is not back by
  // `ready`; the read then verifies it and a newer revision is pulled in place. No grace wait:
  // over the internet a round trip never beats it, so waiting only delays the first frame.
  let cachedCopy: Promise<GraphDocument | undefined> = Promise.resolve(undefined)
  const CACHE_GRACE_MS = 0
  type ReadResult = Awaited<ReturnType<GraphStorage['read']>>
  async function openDocument(network: Promise<ReadResult>) {
    let settled = false
    network.then(() => { settled = true }, () => { settled = true })
    const cached = await cachedCopy
    if (!cached || cached.collaborative || !cached.bytes.length) return { document: await network, cached: false, verify: undefined }
    if (!settled) await Promise.race([network.catch(() => {}), new Promise(resolve => setTimeout(resolve, CACHE_GRACE_MS))])
    if (settled) return { document: await network, cached: false, verify: undefined }
    // Verified outside the startup path (after sync.open): a newer server copy is pulled into the canvas at once.
    const verify = () => network.then(latest => {
      if (closed || !latest) return
      if (sync.offer(latest)) send('remote-check')
    }, error => {
      // A gateway blip: the next remote pull's head probe verifies the cached copy just the same.
      if (closed || isTransientError(error)) return
      emit('loadFailed'); emit('error', `无法确认服务器上的最新版本，当前显示本机缓存：${error instanceof Error ? error.message : String(error)}`)
    })
    return { document: cached, cached: true, verify }
  }
  const flushes = new Map<string, { resolve: () => void; reject: (error: Error) => void; timer: ReturnType<typeof setTimeout> }>()
  async function flush() {
    const deadline = Date.now() + 45000
    while (!closed && !booted && Date.now() < deadline) await new Promise(resolve => setTimeout(resolve, 50))
    if (closed) throw new Error('编辑器已关闭')
    if (!booted) throw new Error('编辑器尚未就绪')
    return new Promise<void>((resolve, reject) => {
      const id = createUuid()
      const timer = setTimeout(() => { flushes.delete(id); reject(new Error('保存超时，请重试或下载文件')) }, 30000)
      flushes.set(id, { resolve, reject, timer })
      frame?.contentWindow?.postMessage({ channel, version: 1, session, type: 'flush', id }, location.origin)
    })
  }
  /** Leave (close/switch/route) contract: the canvas is hidden until `presented`, so a loading or
   * failed-startup editor holds no authored content and closes without waiting
   * for boot. A presented editor must flush; a real save failure rejects. */
  async function flushBeforeLeave() {
    if (!presented) return
    await flush()
  }
  async function changeGallery(command: GalleryCommand) {
    if (closed) throw new Error('编辑器已关闭')
    if (!booted) throw new Error('编辑器尚未就绪')
    // Vue selection arrays are reactive proxies, which postMessage cannot clone.
    const payload: GalleryCommand = JSON.parse(JSON.stringify(command))
    await new Promise<void>((resolve, reject) => {
      const id = createUuid()
      const timer = setTimeout(() => { flushes.delete(id); reject(new Error('图库保存超时，请重试保存或下载文件')) }, 45000)
      flushes.set(id, { resolve, reject, timer })
      frame?.contentWindow?.postMessage({ channel, version: 1, session, type: 'gallery-command', id, payload }, location.origin)
    })
  }
  let timer: ReturnType<typeof setTimeout> | undefined
  function send(type: string, payload?: unknown) {
    frame?.contentWindow?.postMessage({ channel, version: 1, session, type, payload }, location.origin)
  }
  function download(bytes: Uint8Array) {
    const url = URL.createObjectURL(new Blob([new Uint8Array(bytes)], { type: 'application/vnd.project-graph' }))
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = graphFileName(props.title).replace(/[\\/:*?"<>|]/g, '_')
    anchor.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  async function onMessage(event: MessageEvent) {
    const message = event.data
    if (closed || !frame || event.source !== frame.contentWindow || event.origin !== location.origin
      || message?.channel !== channel || message.version !== 1 || message.session !== session) return
    const respond = (payload: unknown, error?: string) => frame?.contentWindow?.postMessage({
      channel, version: 1, session, type: 'response', id: message.id, payload, error,
    }, location.origin)
    try {
      if (message.type === 'canvas-focus') emit('focus')
      if (message.type === 'keyboard-hints') emit('hints', message.payload)
      if (message.type === 'canvas-mode') emit('mode', message.payload)
      if (message.type === 'ready' && !ready && !initializing) {
        initializing = true
        clearTimeout(timer)
        const early = preload; preload = undefined
        const opened = await openDocument(early && Date.now() - early.at < PRELOAD_MAX_AGE ? early.result : props.storage.read(props.documentId))
      if (closed) return
        const document = opened.document
        const collaboration = document?.collaborative ? await props.storage.collaborationCredentials?.(props.documentId) : null
        if (closed) return
        sync.open(document)
        opened.verify?.()
        readOnly = sync.readOnly
        ready = true
        // Ready was answered; the frame must now present the canvas in bounded time.
        presentTimer = setTimeout(() => failLoad('编辑器加载超时，请重新打开。'), 60000)
        // Lazy: an object-stored graph arrived without its PRG; the frame waits for the snapshot.
        const lazy = !!collaboration && !!document?.collaborative && !document.bytes.length
        respond({ title: graphFileName((opened.cached && props.title) || (document?.title ?? props.title)), bytes: document?.bytes.length ? document.bytes : null, lazy, createdAt: document?.createdAt, readOnly,
          collaboration, sync: !!props.storage.head, theme: hostTheme(), detailsActive: !!props.detailsActive, detailsTarget: props.detailsTarget || undefined, sharedToolbar: !!props.sharedToolbar, viewStateKey: props.viewStateKey })
      } else if (message.type === 'full-content' && ready) {
        // Lazy-open fallback: the snapshot did not arrive in time, read the whole PRG.
        const document = await props.storage.read(props.documentId, { content: true })
        if (closed) return
        respond({ bytes: document?.bytes ?? null })
      } else if (message.type === 'clipboard-write' && ready) {
        setGraphClipboard(props.storage.clipboardScope ?? location.origin, message.payload)
        respond({ stored: true })
      } else if (message.type === 'clipboard-read' && ready) {
        respond(getGraphClipboard(props.storage.clipboardScope ?? location.origin))
      } else if (message.type === 'collaboration-credentials' && ready) {
        respond(await props.storage.collaborationCredentials?.(props.documentId))
      } else if (message.type === 'write' && ready) {
        if (readOnly) throw new Error('此文件为只读')
        if (!(message.payload?.bytes instanceof Uint8Array)) throw new Error('编辑器文档格式错误')
        const document = await sync.write(message.payload.bytes)
        // The component (documentId key) is gone: never report into a newer document.
        if (closed) return
        respond({ revision: document.revision, mergedBytes: document.merged ? document.bytes : undefined })
        emit('saved', { revision: document.revision, updatedAt: document.updatedAt })
      } else if (message.type === 'remote-pull' && ready && props.storage.head) {
        let result
        try { result = await sync.pull(Number(message.payload?.known) || 0) } catch (error) {
          if (closed || !isTransientError(error)) throw error
          pullFailingSince ||= Date.now()
          if (!pullErrorShown && Date.now() - pullFailingSince >= PULL_OUTAGE_MS) emit('error', pullErrorShown = `与服务器的同步中断：${error instanceof Error ? error.message : String(error)}`)
          respond(null)
          return
        }
        if (closed) return
        pullFailingSince = 0
        if (pullErrorShown) { emit('errorCleared', pullErrorShown); pullErrorShown = '' }
        respond(result)
      } else if (message.type === 'remote-accept' && ready) {
        const revision = await sync.accept(Number(message.payload?.revision))
        if (closed) return
        respond({ revision })
      } else if (message.type === 'gallery-state') { emit('gallery', message.payload)
      } else if (message.type === 'gallery-drag' && frame) {
        const value = message.payload as GalleryCanvasDrag, rect = frame.getBoundingClientRect()
        if (['move', 'end', 'cancel'].includes(value.phase) && Number.isFinite(value.x) && Number.isFinite(value.y) && Array.isArray(value.ids))
          emit('galleryDrag', { ...value, x: rect.left + value.x * rect.width / frame.clientWidth, y: rect.top + value.y * rect.height / frame.clientHeight })
      } else if (message.type === 'gallery-drop') { emit('galleryDrop', message.payload)
      } else if (message.type === 'gallery-result') {
        const pending = flushes.get(message.id)
        if (pending) { clearTimeout(pending.timer); flushes.delete(message.id); message.payload.error ? pending.reject(new Error(message.payload.error)) : pending.resolve() }
      } else if (message.type === 'flushed') {
        const pending = flushes.get(message.payload.id)
        if (pending) { clearTimeout(pending.timer); flushes.delete(message.payload.id); message.payload.error ? pending.reject(new Error(message.payload.error)) : pending.resolve() }
    } else if (message.type === 'status') {
      if (!booted) {
        syncTheme()
        if (props.active === false) send('host-visible', { active: false })
        booted = true
      }
      emit('status', message.payload.state)
    }
      else if (message.type === 'presented') {
      clearTimeout(presentTimer)
      presented = true
      for (const notify of listeners) notify()
      send('gallery-visible', { active: !!props.galleryActive })
    }
      else if (message.type === 'aux-tabs') emit('auxiliary', message.payload)
      else if (message.type === 'menu-model' && Array.isArray(message.payload)) emit('menu', message.payload)
      else if (message.type === 'host-command' && ready && typeof message.payload?.command === 'string') emit('command', message.payload.command)
      else if (message.type === 'selection-details') emit('details', message.payload)
      // Hovering a node for a moment fetches its linked document before the click.
      else if (message.type === 'details-hover') { const body = nodeBodyState(message.payload?.details, true); if (body.kind === 'linked') void import('@/features/notes/noteDocPrefetch').then(module => module.prefetchNoteDoc(body.documentId)) }
      else if (message.type === 'error') { if (booted) emit('error', message.payload.message); else failLoad(message.payload.message) }
      else if (message.type === 'exported' && message.payload?.bytes instanceof Uint8Array) download(message.payload.bytes)
    } catch (error) {
      if (closed) return
      const text = error instanceof Error ? error.message : String(error)
      if (message.type === 'ready' && !ready) initializing = false
      respond(null, text)
      if (message.type === 'ready' && !ready) failLoad(text); else emit('error', text)
    }
  }
  /** Startup failures need reopening; once booted, errors are save/edit errors. */
  function failLoad(text: string) {
    if (closed || presented || failed) return
    failed = true; clearTimeout(timer); clearTimeout(presentTimer)
    emit('loadFailed'); emit('error', text)
  }
  function resetView() { if (booted) send('view-reset') }
  function detectFocus() { queueMicrotask(() => { if (!closed && document.activeElement === frame) emit('focus') }) }
  function mount(element: HTMLIFrameElement) {
    if (closed || frame) return
    frame = element
    window.addEventListener('blur', detectFocus)
    window.addEventListener('message', onMessage)
    themeObserver = new MutationObserver(syncTheme)
    for (let ancestor: HTMLElement | null = frame; ancestor; ancestor = ancestor.parentElement) {
      themeObserver.observe(ancestor, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
    }
    cachedCopy = props.storage.cached?.(props.documentId).catch(() => undefined) ?? cachedCopy
    const early = props.storage.read(props.documentId)
    void early.catch(() => {})
    preload = { at: Date.now(), result: early }
    timer = setTimeout(() => failLoad('编辑器尚未就绪，请确认插件资源已构建，或重新打开。'), 45000)
  }

  function dispose() {
    if (closed) return
    closed = true
    window.removeEventListener('blur', detectFocus)
    window.removeEventListener('message', onMessage)
    themeObserver?.disconnect()
    sync.close()
    preload = undefined
    clearTimeout(timer)
    clearTimeout(presentTimer)
    for (const pending of flushes.values()) {
      clearTimeout(pending.timer)
      pending.reject(new Error('编辑器已关闭'))
    }
    flushes.clear()
    listeners.clear()
    frame = undefined
  }

  return {
    src: `/plugins/project-graph/embed.html?session=${session}`,
    mount, dispose,
    focus() { if (!closed) emit('focus') },
    update(next: Omit<GraphCanvasOptions, 'documentId' | 'storage'>) {
      if (closed) return
      const previous = props
      props = { ...props, ...next }
      if (props.galleryActive !== previous.galleryActive) send('gallery-visible', { active: !!props.galleryActive })
      if (booted && (props.active !== false) !== (previous.active !== false)) send('host-visible', { active: props.active !== false })
      if (props.sharedToolbar !== previous.sharedToolbar) send('shared-toolbar', { active: !!props.sharedToolbar })
      if (props.detailsActive !== previous.detailsActive) send('details-visible', { active: !!props.detailsActive })
    },
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    handle: {
      isPresented: () => presented,
      resetView,
      previewGalleryItem: (value: { documentId: string; itemId: string } | null) => send('gallery-item-drag', value),
      changeGallery,
      requestMode: () => send('canvas-mode-request'),
      setMode: (mode: string, color?: number[]) => send('canvas-mode-set', { mode, color }),
      focusAuxiliary: (id: string) => send('aux-focus', { id }),
      closeAuxiliary: (id: string) => send('aux-close', { id }),
      refreshMenu: () => { if (booted) send('menu-request') },
      executeMenu: (id: string) => { frame?.contentWindow?.focus(); send('menu-execute', { id }) },
      updateDetails: (id: string, value: unknown[]) => send('details-change', { id, value }),
      setReference: (id: string, value: unknown[]) => send('details-reference', { id, value }),
      focusNode: (id: string) => send('focus-node', { id }),
      flush, flushBeforeLeave,
      save: () => send('save'),
      exportDocument: () => send('export'),
    },
  }
}

export type GraphCanvasHandle = ReturnType<typeof createGraphCanvasController>['handle']
