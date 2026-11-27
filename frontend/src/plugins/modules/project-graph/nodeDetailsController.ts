import { hasPlateContent, emptyPlateValue } from '@/components/rich-text/plateValue'
import { writePlateContent, readPlateContent } from '@/components/rich-text/plateDocument'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import type { NoteDocumentEditorHandle } from '@/features/notes/components/NoteDocumentEditor'
import type { NoteNode } from '@/api/noteRepository'
import { createWorkspaceState } from '@/utils/workspaceState'
import type { GraphNodeDetails } from './storage'
import { nodeBodyState, type NodeDocumentAction } from './documentRefs'
import { createPendingDocument, pendingDraftPrefix } from './pendingDocument'

export interface PendingDocumentHost {
  graphId: string
  create(nodeId: string): Promise<string>
  save(documentId: string, value: unknown[]): Promise<void>
}
export interface NodeDetailsInput {
  node: GraphNodeDetails | null
  readOnly: boolean
  pendingHost: PendingDocumentHost | undefined
  warmEditor: boolean
}
type Callbacks = {
  change(id: string, value: unknown[]): void
  document(id: string, action: NodeDocumentAction, documentId?: string): void
}

/** Node selection, editing permissions and draft handoff belong to the panel across renders. */
export function createNodeDetailsController(initial: NodeDetailsInput, callbacks: Callbacks) {
  const { cell: ref, record, computed, watch, afterUpdate, dispose: disposeState } = createWorkspaceState()
  const props = record(initial)
  const subscribers = new Set<() => void>()
  let disposed = false

  /** A node body is an independent document (normal path), a legacy inline body
   * (editable until promoted), an unresolved imported reference, or nothing yet.
   * A blank node reads as an empty pane and never starts a new inline body:
   * switching it to edit mode creates its independent document. The graph role governs references only; a linked document's own
   * ACL governs reading/editing/sharing it. */
  /** A blank node's first edit types into memory at once; its document is created in
   * the background on the first keystroke (not on entering edit mode) and receives the
   * draft before the linked editor takes over. Gateway blips retry by themselves. */
  type Pending = ReturnType<typeof createPendingDocument> & { nodeId: string }
  const pendingJobs = new Set<Pending>()
  const pending = ref<Pending | null>(null), pendingStatus = ref(''), pendingSeed = ref<unknown[]>([])
  const pendingActive = computed(() => !!pending.value && pending.value.nodeId === props.node?.id)
  // After the last save the typed editor stays on screen (read-only) until the
  // linked editor has loaded that document: no blank flash, edit mode carries over.
  const handoff = ref<string | null>(null)
  const pendingShown = computed(() => pendingActive.value || (!!handoff.value && handoff.value === props.node?.id))
  const pendingFailed = computed(() => pendingActive.value && pendingStatus.value === 'failed')
  function startPending(nodeId: string, clientKey?: string, seed: unknown[] = []) {
    const host = props.pendingHost!
    const item = Object.assign(createPendingDocument({ graphId: host.graphId, nodeId, clientKey, storage: localStorage,
      create: () => host.create(nodeId), save: (id, value) => host.save(id, value),
      onChange: state => {
        if (state.status === 'saved') pendingJobs.delete(item)
        if (disposed || pending.value !== item) return
        pendingStatus.value = state.status
        // Hand over only once every keystroke is in the document.
        if (state.status === 'saved') { editAfterCreate = nodeId; handoff.value = nodeId; pending.value = null; if (props.node?.id === nodeId) editing.value = true }
      } }), { nodeId })
    pendingJobs.add(item)
    pending.value = item; pendingSeed.value = seed; pendingStatus.value = item.status
    if (seed.length) item.input(seed)
    return item
  }
  /** Entering edit mode on a blank node and leaving without typing leaves nothing behind. */
  function dropIdlePending() {
    if (pending.value?.status !== 'idle') return
    pending.value.stop(); pendingJobs.delete(pending.value); pending.value = null; pendingStatus.value = ''
  }
  function retryPending() { if (pending.value) void pending.value.retry() }
  // Drafts left by a closed tab or failed allocation resume (create is idempotent per node).
  function restoreDrafts() {
    const host = props.pendingHost
    if (!host) return
    const prefix = pendingDraftPrefix(host.graphId)
    for (const key of Object.keys(localStorage).filter(key => key.startsWith(prefix))) {
      const [nodeId, clientKey] = key.slice(prefix.length).split(':')
      try { const draft = JSON.parse(localStorage.getItem(key) || 'null'); if (nodeId && clientKey && Array.isArray(draft?.value)) startPending(nodeId, clientKey, draft.value) } catch { /* keep the raw draft */ }
    }
  }
  const body = computed(() => nodeBodyState(props.node?.value, hasPlateContent(props.node?.value ?? [])))
  const documentId = computed(() => !pendingActive.value && body.value.kind === 'linked' ? body.value.documentId : null)
  // The shared note editor (~1MB) is its own chunk, loaded in parallel with the graph
  // request instead of blocking the page chunk; the template ref resolves once it loads.
  const linked = ref<NoteDocumentEditorHandle | null>(null)
  const linkedState = ref<{ note: NoteNode | null; editable: boolean }>({ note: null, editable: false })
  const currentLinked = computed(() =>
    documentId.value && String(linkedState.value.note?.id ?? '') === documentId.value ? linkedState.value : null)
  // The shared note editor chunk (~1MB) is fetched when a linked body is first shown, not with the
  // canvas (the workspace warms it on idle); once mounted it stays, so a switch still flushes first.
  const linkedNeeded = ref(false)
  watch(() => documentId.value, id => { if (id) linkedNeeded.value = true }, { immediate: true })
  // Warm the local Plate iframe after the canvas is ready or a blank node is
  // selected; keep it mounted so the first edit does not start a network cold load.
  const inlineNeeded = ref(false)
  /** Warm the actual editable runtime, not just its Vue wrapper. Hidden/read-only
   * warming neither allocates a document nor creates a pending draft. */
  function warm() { inlineNeeded.value = true }
  watch(() => props.warmEditor || (!!props.node && body.value.kind === 'none'), needed => { if (needed) warm() }, { immediate: true })
  watch(() => !!props.node && (pendingShown.value || body.value.kind === 'inline'), shown => { if (shown) inlineNeeded.value = true }, { immediate: true })
  const linkedNote = ref<NoteNode | null>(null)
  // Document ID whose load finished (note or null); capabilities are unknown before.
  const loadedDocumentId = ref<string | null>(null)
  function documentLoaded(note: NoteNode | null, id: string | null) {
    if (disposed || id !== documentId.value) return
    linkedNote.value = note
    loadedDocumentId.value = id
    if (id && props.node?.id === handoff.value) handoff.value = null
  }
  // Keep the inline editor runtime warm across selections. The bridge carries the
  // source node ID on each edit, including messages queued before a selection change.
  const content = computed(() => writePlateContent(pendingShown.value ? (pendingSeed.value.length ? pendingSeed.value : emptyPlateValue()) : body.value.kind === 'inline' ? props.node!.value : emptyPlateValue()))
  const editor = ref<PlateEditorHandle | null>(null)
  // Reading is a presentation choice, separate from permission to edit.
  // Each newly selected object starts in reading mode; queued edits retain their ID.
  const editing = ref(false), switching = ref(false), switchError = ref('')
  const organizing = ref(false)
  const canOrganize = computed(() => canEdit.value && editing.value
    && (body.value.kind === 'inline' || (body.value.kind === 'linked' && currentLinked.value?.note?.format_type === 'plate')))
  const canEditGraph = computed(() => !!props.node && !props.readOnly && !props.node.readOnly)
  // A body is editable only where both the graph (role, not a transient node lease) and its
  // document allow it: the intersection, so neither permission can widen the other.
  const graphWritable = computed(() => !!props.node && !props.readOnly && !props.node.graphReadOnly)
  const canEdit = computed(() => {
    if (pendingActive.value) return graphWritable.value
    if (body.value.kind === 'linked') return graphWritable.value && Boolean(currentLinked.value?.editable)
    return body.value.kind !== 'unresolved' && canEditGraph.value
  })
  /** One sentence on why the body is read-only (null while editable or still unknown). */
  const readOnlyReason = computed(() => {
    if (!props.node || canEdit.value || (body.value.kind === 'none' && !pendingActive.value)) return null
    if (!graphWritable.value) return '导图只读，正文不可编辑'
    if (body.value.kind === 'linked' && loadedDocumentId.value === documentId.value && linkedNote.value) return '正文未授权编辑'
    return null
  })
  // After "edit" on a blank node creates its document, continue in edit mode there.
  let editAfterCreate: string | null = null
  // The pending intent survives the transient empty selection of an editor reopen.
  watch([() => props.node?.id, documentId], ([id, docId]) => {
    switchError.value = ''
    if (pending.value && id !== pending.value.nodeId) dropIdlePending()
    if (pending.value && id === pending.value.nodeId) { editing.value = true; return }
    if (editAfterCreate && id === editAfterCreate && docId) { editAfterCreate = null; editing.value = true; return }
    if (id && id !== editAfterCreate) editAfterCreate = null
    editing.value = false
  })
  // Keep an edit intent while the linked document is still loading; drop it only
  // once its own capabilities are known (e.g. viewer-only or unavailable).
  watch([canEdit, loadedDocumentId], ([value]) => {
    if (!value && !(documentId.value && loadedDocumentId.value !== documentId.value)) editing.value = false
  })
  // Entering edit mode (including the hand-over to a just-created document) puts the
  // caret in the body. The linked editor may still be mounting, so retry briefly.
  let focusTimer: ReturnType<typeof setTimeout> | undefined
  function focusBody(tries = 30) {
    clearTimeout(focusTimer)
    if (disposed || !editing.value) return
    const inline = pendingShown.value || body.value.kind === 'inline'
    const done = inline ? (editor.value?.focus(), !!editor.value)
      : documentId.value && canEdit.value && linked.value?.focus()
    if (!done && tries > 0) focusTimer = setTimeout(() => focusBody(tries - 1), 100)
  }
  // A double-click entry puts the caret where the user clicked instead of the body start.
  let caretAt: number | null = null
  watch(editing, (value, old) => {
    if (!value || old) return
    const point = caretAt; caretAt = null
    void afterUpdate(() => point !== null ? placeCaret(point) : focusBody())
  })
  watch(handoff, (value, old) => { if (!value && old && editing.value && props.node?.id === old) void afterUpdate(() => focusBody()) })
  async function toggleMode() {
    if (disposed || !canEdit.value || switching.value || !props.node) return
    if (!editing.value) {
      if (body.value.kind === 'none') { createDocument(); return }
      editing.value = true; return
    }
    switching.value = true
    // Leaving edit mode first persists the final keystroke of either editor.
    try { await (documentId.value ? linked.value?.flush() : editor.value?.flush()); editing.value = false; switchError.value = ''; dropIdlePending() }
    catch (error) { switchError.value = String(error) }
    finally { switching.value = false }
  }
  /** Double-clicking the body in reading mode enters edit mode (the header toggle stays as the visible entry).
   * The body renders in same-origin editor iframes whose events never reach the host, so the
   * listener is attached inside each frame; the caret then lands where the user double-clicked. */
  let root: HTMLElement | null = null
  async function readingDblclick(event: MouseEvent, frame?: HTMLIFrameElement) {
    if (disposed || editing.value || !canEdit.value || switching.value) return
    if ((event.target as Element | null)?.closest?.('a,button,input,textarea,select')) return
    event.preventDefault()
    const doc = (event.target as Node | null)?.ownerDocument
    const editor = (event.target as Element | null)?.closest?.('[data-slate-editor]')
    const point = doc?.caretRangeFromPoint?.(event.clientX, event.clientY)
    doc?.getSelection()?.removeAllRanges()
    // Edit mode adds a toolbar above the body, so remember the text position, not the screen point.
    if (frame && editor && point && editor.contains(point.startContainer)) caretAt = textOffset(editor, point.startContainer, point.startOffset)
    await toggleMode()
    if (!editing.value) caretAt = null
  }
  function textNodes(root: Node) {
    const walker = root.ownerDocument!.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */)
    const nodes: Text[] = []
    for (let node = walker.nextNode(); node; node = walker.nextNode()) nodes.push(node as Text)
    return nodes
  }
  function textOffset(root: Node, container: Node, offset: number) {
    let total = 0
    for (const node of textNodes(root)) {
      if (node === container) return total + offset
      total += node.data.length
    }
    return total
  }
  /** Puts the caret at text offset `target` of the body editor once it became editable. */
  async function placeCaret(target: number) {
    const targetNode = props.node?.id
    let placed = 0
    for (let attempt = 0; attempt < 40 && placed < 3; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 50))
      if (disposed || !editing.value || props.node?.id !== targetNode) return
      for (const frame of root?.querySelectorAll('iframe') ?? []) {
        const doc = frame.contentDocument
        const editor = doc?.querySelector<HTMLElement>('[data-slate-editor][contenteditable="true"]')
        if (!doc || !editor || !frame.getClientRects().length) continue
        let rest = target, range: Range | null = null
        for (const node of textNodes(editor)) {
          if (rest <= node.data.length) { range = doc.createRange(); range.setStart(node, rest); break }
          rest -= node.data.length
        }
        if (!range) continue
        placed++
        editor.focus({ preventScroll: true })
        range.collapse(true)
        const selection = doc.getSelection()
        selection?.removeAllRanges(); selection?.addRange(range)
        // The editor may still settle its own selection right after becoming editable.
        await new Promise(resolve => setTimeout(resolve, 150))
        const now = selection?.rangeCount ? selection.getRangeAt(0) : null
        if (now && now.startContainer === range.startContainer && now.startOffset === range.startOffset) return
        break
      }
    }
  }
  const isFrame = (value: unknown): value is HTMLIFrameElement => (value as Element | null)?.tagName === 'IFRAME'
  const watchedFrames = new Map<HTMLIFrameElement, { doc: Document; handler: (event: MouseEvent) => void }>()
  function watchFrame(frame: HTMLIFrameElement) {
    const doc = frame.contentDocument
    const previous = watchedFrames.get(frame)
    if (!doc || previous?.doc === doc) return
    if (previous) previous.doc.removeEventListener('dblclick', previous.handler)
    const handler = (event: MouseEvent) => { void readingDblclick(event, frame) }
    watchedFrames.set(frame, { doc, handler })
    doc.addEventListener('dblclick', handler)
  }
  function watchFrames() {
    for (const [frame, { doc, handler }] of watchedFrames) {
      if (root?.contains(frame)) continue
      doc.removeEventListener('dblclick', handler)
      watchedFrames.delete(frame)
    }
    root?.querySelectorAll('iframe').forEach(watchFrame)
  }
  // iframe loads reach the enclosing panel in the capture phase.
  const frameLoaded = (event: Event) => { if (isFrame(event.target)) watchFrames() }
  function mount(element: HTMLElement) {
    if (root === element) return
    const firstMount = !root
    root?.removeEventListener('load', frameLoaded, true)
    root = element
    root.addEventListener('load', frameLoaded, true)
    watchFrames()
    if (firstMount) restoreDrafts()
  }
  async function flush() { await linked.value?.flush(); await editor.value?.flush() }
  async function organize() {
    if (!canOrganize.value || organizing.value) throw new Error('请先选中文档并切换到编辑模式')
    organizing.value = true
    try {
      const result = await (documentId.value ? linked.value?.organize() : editor.value?.organize())
      if (!result) throw new Error('正文编辑器尚未就绪')
      return result
    } finally { organizing.value = false }
  }
  /** The normal first edit of a blank node: create its document, then edit it. */
  function createDocument() {
    if (!props.node || !canEditGraph.value) return
    if (props.pendingHost) { startPending(props.node.id); editing.value = true; return }
    editAfterCreate = props.node.id; request('create')
  }
  function request(action: NodeDocumentAction, id?: string) { if (props.node) callbacks.document(props.node.id, action, id) }
  /** A legacy inline body can be moved into a new independent document (header action). */
  const canPromote = computed(() => !!props.node && body.value.kind === 'inline' && canEditGraph.value)
  function promote() { if (canPromote.value) request('promote') }
  // A late queued inline edit must never overwrite a node that is no longer inline.
  function inlineChange(id: string, value: string) {
    if (disposed) return
    if (id.endsWith(':pending')) {
      if (!pending.value || id !== pending.value.nodeId + ':pending' || props.readOnly || props.node?.graphReadOnly) return
      // The editor's own normalisation of the empty body is not an edit.
      const next = readPlateContent(value)
      if (pending.value.status !== 'idle' || hasPlateContent(next)) pending.value.input(next)
      return
    }
    if (!id || props.readOnly || props.node?.readOnly || (id === props.node?.id && body.value.kind !== 'inline')) return
    callbacks.change(id, readPlateContent(value))
  }
  /** Header times: a linked body shows its document's times, not the node's. */
  const times = computed(() => {
    if (!documentId.value) return { createdAt: props.node?.createdAt ?? null, updatedAt: props.node?.updatedAt ?? null }
    // The panel's live note follows local saves; the loaded note is the fallback.
    const note = currentLinked.value?.note ?? (loadedDocumentId.value === documentId.value ? linkedNote.value : null)
    return { createdAt: note?.created_at || null, updatedAt: note?.updated_at || null }
  })
  const pad = (value: number) => String(value).padStart(2, '0')
  // The dock header is one line: drop the parts shared with today; the tooltip keeps the full time.
  function timeLabel(value?: number | null) {
    if (!value) return '补齐中'
    const date = new Date(value), now = new Date(), clock = `${pad(date.getHours())}:${pad(date.getMinutes())}`
    if (date.toDateString() === now.toDateString()) return clock
    const day = `${pad(date.getMonth() + 1)}/${pad(date.getDate())}`
    return `${date.getFullYear() === now.getFullYear() ? day : `${date.getFullYear()}/${day}`} ${clock}`
  }
  function timeTitle(value?: number | null) {
    return value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '补齐中'
  }
  // The header owns the document link, promotion, mode switch and timestamps; see GraphWorkspace #details-title/#details-actions.
  /** Sharing belongs to the document's own ACL: only its managers see the entry. */
  const canShare = computed(() => !!documentId.value && !!currentLinked.value?.note?.access?.capabilities?.can_manage_access)

  const snapshot = computed(() => ({
    node: props.node, body: body.value, switchError: switchError.value,
    readOnlyReason: readOnlyReason.value, graphWritable: graphWritable.value,
    pendingActive: pendingActive.value, pendingStatus: pendingStatus.value, pendingShown: pendingShown.value,
    pendingFailed: pendingFailed.value, linkedNeeded: linkedNeeded.value, inlineNeeded: inlineNeeded.value,
    canShare: canShare.value, canEdit: canEdit.value, canOrganize: canOrganize.value,
    organizing: organizing.value, editing: editing.value, switching: switching.value, times: times.value,
    documentId: documentId.value, canPromote: canPromote.value, canEditGraph: canEditGraph.value,
    content: content.value,
  }))
  watch(snapshot, () => { for (const subscriber of subscribers) subscriber() })

  return {
    getSnapshot: () => snapshot.value,
    subscribe(callback: () => void) { subscribers.add(callback); return () => { subscribers.delete(callback) } },
    update(next: NodeDetailsInput) { if (!disposed) Object.assign(props, next) },
    mount, watchFrames, readingDblclick, warm, toggleMode, retryPending, flush, organize, promote,
    inlineChange, documentLoaded, timeLabel, timeTitle,
    setPlate(handle: PlateEditorHandle | null) { editor.value = handle },
    setLinked(handle: NoteDocumentEditorHandle | null) { linked.value = handle },
    setLinkedState(note: NoteNode | null, editable: boolean) {
      if (!disposed) linkedState.value = { note, editable }
    },
    dispose() {
      if (disposed) return
      disposed = true
      clearTimeout(focusTimer)
      root?.removeEventListener('load', frameLoaded, true)
      root = null
      for (const { doc, handler } of watchedFrames.values()) doc.removeEventListener('dblclick', handler)
      watchedFrames.clear()
      for (const item of pendingJobs) item.stop()
      pendingJobs.clear()
      linked.value?.dispose()
      subscribers.clear()
      disposeState()
    },
  }
}
