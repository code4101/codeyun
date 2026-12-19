import type { PlateDraftSubmission } from '../../features/agent-tasks/agentTaskModel'
import { subscribeDocumentAgentStatus, type DocumentAgentStatus } from './documentAgentStatus'
import { readPlateContent, writePlateContent } from './plateDocument'
import { isPlateFrameMessage, plateFrameTheme, postPlateFrame, type PlateFrameSnapshot, type PlateFrameWindow } from './plateFrame'
import { imageUploadFailureMessage, uploadDataImage } from './plateImageUpload'
import { createUuid } from '@/utils/randomId'

export interface PlateEditorOptions {
  modelValue: string
  readOnly?: boolean
  contentKey?: string
  markdown?: boolean
  autoFocus?: boolean
  hideToolbar?: boolean
  saveOnEnter?: boolean
  imagePreviews?: Record<string, string>
  imageUploader?: (dataUrl: string) => Promise<string>
  // The caller owns permissions and document persistence. Both callbacks are
  // needed to offer explicit submission of a conversation draft in the frame.
  submitDraft?: (submission: PlateDraftSubmission) => Promise<{ notice?: string } | void>
  agentCapability?: () => Promise<boolean | null>
}

export interface PlateEditorEvents {
  onModelValueChange?: (value: string) => void
  onChange?: (value: string) => void
  onScopedChange?: (key: string, value: string) => void
  onSave?: () => void
  onCancel?: () => void
  onReady?: (root: HTMLElement) => void
  onError?: (error: string) => void
  onImageUploadError?: (error: string) => void
  onPendingImagesChange?: (count: number) => void
}

interface OrganizeResult { changed: boolean; organized: number; skipped: number }
interface Pending<Result> {
  resolve: (result: Result) => void
  reject: (error: Error) => void
  timer: ReturnType<typeof setTimeout>
}

export interface PlateEditorHandle {
  captureSnapshot: () => void
  flush: () => Promise<void>
  organize: () => Promise<OrganizeResult>
  focus: () => void
  getMarkdown: () => string
  snapshotMarkdown: () => string | undefined
  readonly pendingImages: number
  waitForImages: () => Promise<void>
}

export const plateEditorNotReady = '正文编辑器尚未就绪'

/** One same-origin Plate frame. Vue and React hosts share the document lifecycle
 * while the caller owns drafts, autosave and its transport (including keepalive). */
export function mountPlateFrame(
  frame: HTMLIFrameElement,
  session: string,
  initial: PlateEditorOptions,
  events: PlateEditorEvents,
) {
  let options = initial
  let disposed = false
  let ready = false
  let error = ''
  let lastContent = ''
  let loadId = 0
  let pendingImages = 0
  let focusPending = initial.autoFocus === true
  let capabilityRequest = 0
  let editorRoot: HTMLElement | undefined
  let agentStatuses: DocumentAgentStatus[] = []
  const latestLoads = new Map<string, { loadId: number; markdown?: boolean }>()
  const organizations = new Map<string, Pending<OrganizeResult> & { contentKey: string; loadId: number }>()
  const flushes = new Map<string, Pending<void>>()
  const readyTimer = setTimeout(() => setError('Plate 编辑器尚未就绪，请刷新重试'), 45000)

  function post(type: string, payload?: unknown, id?: string) {
    if (!disposed) postPlateFrame(frame, session, type, payload, id)
  }

  function setError(message: string) {
    if (error === message) return
    error = message
    events.onError?.(message)
  }

  function syncTheme() { if (ready) post('theme', plateFrameTheme(frame)) }
  function syncAgentStatus() { if (ready) post('gai-status', agentStatuses) }
  function syncImagePreviews() { if (ready) post('image-previews', options.imagePreviews ?? {}) }

  function load(content = options.modelValue) {
    if (!ready) return
    try {
      const body = options.markdown ? { markdown: content } : { value: readPlateContent(content) }
      const focus = focusPending && !options.readOnly
      if (focus) focusPending = false
      const contentKey = options.contentKey ?? ''
      lastContent = content
      latestLoads.set(contentKey, { loadId: ++loadId, markdown: options.markdown })
      post('load', { ...body, readOnly: !!options.readOnly, contentKey, loadId, focus,
        baseUrl: options.markdown ? location.href : undefined, hideToolbar: options.hideToolbar })
      setError('')
    } catch (reason) { setError(String(reason)) }
  }

  function update(next: PlateEditorOptions) {
    const previous = options
    options = next
    if (next.contentKey !== previous.contentKey || next.markdown !== previous.markdown
      || (next.modelValue !== previous.modelValue && next.modelValue !== lastContent)) load()
    // Project graph deliberately does not echo edits as modelValue. Mode and
    // toolbar changes must retain the latest value accepted from the frame.
    else if (next.readOnly !== previous.readOnly || next.hideToolbar !== previous.hideToolbar) load(lastContent)
    if (next.imagePreviews !== previous.imagePreviews) syncImagePreviews()
    if (ready && (next.readOnly !== previous.readOnly || next.contentKey !== previous.contentKey
      || Boolean(next.submitDraft && next.agentCapability) !== Boolean(previous.submitDraft && previous.agentCapability))) {
      void replyCapability()
    }
  }

  function acceptChange(payload: PlateFrameSnapshot | undefined) {
    if (error || !payload) return
    const key = payload.contentKey ?? ''
    const load = latestLoads.get(key)
    if (!load || load.loadId !== payload.loadId) return
    const content = load.markdown ? payload.markdown : Array.isArray(payload.value) ? writePlateContent(payload.value) : undefined
    if (content === undefined) return
    // A queued edit belongs to the document that produced it even after the
    // caller switches selection. Only forward it to that document's listener.
    if (key !== (options.contentKey ?? '')) { events.onScopedChange?.(key, content); return }
    if (options.readOnly || payload.loadId !== loadId || content === lastContent) return
    lastContent = content
    events.onScopedChange?.(key, content)
    events.onModelValueChange?.(content)
    events.onChange?.(content)
  }

  /** Unload and keepalive handlers need the final keystroke in the same task. */
  function snapshotValue() {
    if (!ready || options.readOnly) return null
    try {
      return (frame.contentWindow as PlateFrameWindow | null)?.codeyunPlateSnapshot?.(session) ?? null
    } catch { return null } // Cross-origin or torn-down frame.
  }

  function pullSnapshot() { acceptChange(snapshotValue() ?? undefined) }
  function captureOnHide() { if (document.visibilityState !== 'visible') pullSnapshot() }

  function snapshotMarkdown() {
    const snapshot = snapshotValue()
    if (snapshot?.loadId === loadId && typeof snapshot.markdown === 'string') return snapshot.markdown
  }

  function getMarkdown() {
    const markdown = snapshotMarkdown()
    if (markdown === undefined) throw new Error(plateEditorNotReady)
    return markdown
  }

  function requestSave() {
    pullSnapshot()
    events.onSave?.()
  }

  function handleEditorKeydown(event: KeyboardEvent) {
    if (!options.markdown || !options.saveOnEnter || options.readOnly || event.defaultPrevented || event.key !== 'Enter'
      || event.isComposing || event.keyCode === 229 || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return
    event.preventDefault()
    event.stopPropagation()
    if (!event.repeat) requestSave()
  }

  function setEditorRoot(root?: HTMLElement) {
    editorRoot?.removeEventListener('keydown', handleEditorKeydown, true)
    editorRoot = root
    editorRoot?.addEventListener('keydown', handleEditorKeydown, true)
  }

  async function flush() {
    pullSnapshot()
    if (!ready) return
    return new Promise<void>((resolve, reject) => {
      const id = createUuid()
      const timer = setTimeout(() => { flushes.delete(id); reject(new Error('正文保存确认超时')) }, 10000)
      flushes.set(id, { resolve, reject, timer })
      post('flush', undefined, id)
    })
  }

  /** Apply in the live editor so normal history, drafts and saves own it. */
  async function organize() {
    if (!ready || options.readOnly) throw new Error('请先打开可编辑的 Plate 正文')
    return new Promise<OrganizeResult>((resolve, reject) => {
      const id = createUuid()
      const timer = setTimeout(() => { organizations.delete(id); reject(new Error('文档整理确认超时')) }, 10000)
      const contentKey = options.contentKey ?? ''
      organizations.set(id, { resolve, reject, timer, contentKey, loadId })
      post('organize', { contentKey, loadId }, id)
    })
  }

  function focus() {
    if (ready && !options.readOnly) post('focus')
    else focusPending = true
  }

  async function waitForImages() {
    await (frame.contentWindow as PlateFrameWindow | null)?.codeyunPlateWaitForImages?.(session)
  }

  /** null indicates a temporary capability lookup failure. */
  async function replyCapability() {
    const request = ++capabilityRequest
    let canSubmit: boolean | null = false
    if (!options.readOnly && options.submitDraft && options.agentCapability) {
      try { canSubmit = await options.agentCapability() } catch { canSubmit = null }
    }
    if (request === capabilityRequest) post('agent-capability', { canSubmit })
  }

  type DraftRequest = Omit<PlateDraftSubmission, 'sessionMode'> & { session?: string; contentKey?: string; loadId?: number }
  async function submitFromFrame(id: string, payload: DraftRequest | undefined) {
    try {
      if (options.readOnly || !options.submitDraft) throw new Error('当前正文不可提交')
      if (!payload?.conversationId || !payload.draftId || !Array.isArray(payload.blocks)) throw new Error('草稿格式无效')
      if ((payload.contentKey ?? '') !== (options.contentKey ?? '') || payload.loadId !== loadId) throw new Error('正文已切换，请重新提交')
      if (payload.executor !== 'cc' && payload.executor !== 'codex') throw new Error('请选择执行者')
      // The caller must persist exactly the draft blocks the server verifies.
      pullSnapshot()
      const { conversationId, draftId, executor, blocks } = payload
      const result = await options.submitDraft({ conversationId, draftId, executor, blocks,
        ...(payload.session === 'new' ? { sessionMode: 'new' } : {}) })
      post('submit-result', result?.notice ? { ok: true, notice: result.notice } : { ok: true }, id)
    } catch (reason) {
      post('submit-result', { error: reason instanceof Error ? reason.message : String(reason) }, id)
    }
  }

  async function uploadFromFrame(id: string, payload: { dataUrl?: unknown } | undefined) {
    pendingImages += 1
    events.onPendingImagesChange?.(pendingImages)
    try {
      if (options.readOnly) throw new Error('当前正文为只读')
      const url = await (options.imageUploader ?? uploadDataImage)(String(payload?.dataUrl ?? ''))
      post('image-uploaded', { url }, id)
    } catch (reason) {
      post('image-uploaded', { error: reason instanceof Error ? reason.message : String(reason) }, id)
    } finally {
      pendingImages -= 1
      if (!disposed) events.onPendingImagesChange?.(pendingImages)
    }
  }

  function onMessage(event: MessageEvent) {
    if (!isPlateFrameMessage(frame, session, event)) return
    const message = event.data
    switch (message.type) {
      case 'ready':
        ready = true
        syncTheme()
        syncAgentStatus()
        syncImagePreviews()
        load()
        break
      case 'presented': {
        if (message.payload?.loadId !== loadId) break
        const root = frame.contentDocument?.querySelector<HTMLElement>('[data-slate-editor="true"]')
        if (!root) break
        clearTimeout(readyTimer)
        setEditorRoot(root)
        events.onReady?.(root)
        break
      }
      case 'save-markdown': if (options.markdown && !options.readOnly) requestSave(); break
      case 'cancel-markdown': if (options.markdown && !options.readOnly) events.onCancel?.(); break
      case 'flushed': {
        const pending = flushes.get(message.id)
        if (!pending) break
        clearTimeout(pending.timer)
        flushes.delete(message.id)
        pending.resolve()
        break
      }
      case 'organized': {
        const pending = organizations.get(message.id)
        if (!pending) break
        clearTimeout(pending.timer)
        organizations.delete(message.id)
        if (pending.contentKey !== (options.contentKey ?? '') || pending.loadId !== loadId) pending.reject(new Error('正文已切换，请重新整理'))
        else if (message.payload?.error) pending.reject(new Error(message.payload.error))
        else { pullSnapshot(); pending.resolve(message.payload) }
        break
      }
      case 'agent-capability-request': void replyCapability(); break
      case 'submit-draft': void submitFromFrame(message.id, message.payload); break
      case 'upload-image': void uploadFromFrame(message.id, message.payload); break
      case 'image-upload-failed': events.onImageUploadError?.(imageUploadFailureMessage(message.payload?.reason)); break
      case 'error': clearTimeout(readyTimer); setError(String(message.payload?.message)); break
      case 'change': acceptChange(message.payload); break
    }
  }

  const stopAgentStatus = subscribeDocumentAgentStatus(tasks => { agentStatuses = tasks; syncAgentStatus() })
  window.addEventListener('message', onMessage)
  // Best-effort capture for callers without an explicit autosave callback.
  window.addEventListener('pagehide', pullSnapshot, true)
  window.addEventListener('beforeunload', pullSnapshot, true)
  document.addEventListener('visibilitychange', captureOnHide, true)
  const themeObserver = new MutationObserver(syncTheme)
  for (let element: HTMLElement | null = frame; element; element = element.parentElement) {
    themeObserver.observe(element, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
  }

  function dispose() {
    disposed = true
    ready = false
    setEditorRoot()
    stopAgentStatus()
    themeObserver.disconnect()
    clearTimeout(readyTimer)
    for (const pending of [...organizations.values(), ...flushes.values()]) {
      clearTimeout(pending.timer)
      pending.reject(new Error('正文编辑器已关闭'))
    }
    organizations.clear()
    flushes.clear()
    window.removeEventListener('message', onMessage)
    window.removeEventListener('pagehide', pullSnapshot, true)
    window.removeEventListener('beforeunload', pullSnapshot, true)
    document.removeEventListener('visibilitychange', captureOnHide, true)
  }

  return {
    update, dispose, captureSnapshot: pullSnapshot, flush, organize, focus, getMarkdown, snapshotMarkdown, waitForImages,
    get pendingImages() { return pendingImages },
  }
}
