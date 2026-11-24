<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { readPlateContent, writePlateContent } from './rich-text/plateDocument'
import { subscribeDocumentAgentStatus, type DocumentAgentStatus } from './rich-text/documentAgentStatus'
import type { PlateDraftSubmission } from '../features/agent-tasks/agentTaskModel'
import { ElMessage } from 'element-plus'
import { imageUploadFailureMessage, uploadDataImage } from './rich-text/plateImageUpload'
/** Editor-only bridge. The caller owns identity, permissions, drafts and persistence.
 * Conversation drafts are submitted only through the host's `submitDraft`
 * (explicit user action, correlated by request id); `agentCapability` says
 * whether this editor may invoke local agents at all. Without both the frame
 * shows conversations but offers no submit. */
const props = defineProps<{ modelValue: string; readOnly?: boolean; contentKey?: string;
  markdown?: boolean; autoFocus?: boolean; hideToolbar?: boolean; saveOnEnter?: boolean; imagePreviews?: Record<string, string>; imageUploader?: (dataUrl: string) => Promise<string>;
  submitDraft?: (submission: PlateDraftSubmission) => Promise<{ notice?: string } | void>; agentCapability?: () => Promise<boolean | null> }>()
const emit = defineEmits<{ 'update:modelValue': [value: string]; change: [value: string]; 'scoped-change': [key: string, value: string]; save: []; cancel: []; ready: [root: HTMLElement] }>()
const frame = ref<HTMLIFrameElement>(), error = ref(''), presented = ref(false)
const pendingImages = ref(0)
const session = crypto.randomUUID(), channel = 'codeyun.plate'
const src = `/plugins/project-graph/plate.html?session=${session}`
const organizations = new Map<string, { resolve: (result: { changed: boolean; organized: number; skipped: number }) => void; reject: (error: Error) => void; timer: ReturnType<typeof setTimeout>; contentKey: string; loadId: number }>()
const flushes = new Map<string, { resolve: () => void; reject: (error: Error) => void; timer: ReturnType<typeof setTimeout> }>()
let themeObserver: MutationObserver | undefined
let stopAgentStatus: (() => void) | undefined
let editorRoot: HTMLElement | undefined
let agentStatuses: DocumentAgentStatus[] = []
function syncAgentStatus() {
  if (ready) frame.value?.contentWindow?.postMessage({ channel, version: 1, session, type: 'gai-status', payload: agentStatuses }, location.origin)
}
onBeforeUnmount(() => stopAgentStatus?.())
function syncTheme() {
  const style = getComputedStyle(frame.value ?? document.documentElement)
  const read = (name: string, fallback: string) => style.getPropertyValue(name).trim() || fallback
  frame.value?.contentWindow?.postMessage({ channel, version: 1, session, type: 'theme', payload: {
    background: read('--reader-content', read('--el-bg-color', '#fff')), panel: read('--reader-panel', read('--el-fill-color-light', '#f5f7fa')),
    text: read('--reader-text', read('--el-text-color-primary', '#303133')), border: read('--reader-border', read('--el-border-color', '#dcdfe6')), dark: !!frame.value?.closest('.is-reader-theme-dark, .dark')
  } }, location.origin)
}
/** Pull the frame's current value synchronously (same-origin contract in
 * plateEntry.tsx) and handle it like a change message. Unload handlers and
 * flushes cannot wait for postMessage; this runs in the same task, so the
 * caller's draft/autosave engine records the final keystroke immediately. */
type Snapshot = { value?: unknown; contentKey?: string; loadId?: number; markdown?: string }
type FrameWindow = Window & {
  codeyunPlateSnapshot?: (session: string) => Snapshot | null
  codeyunPlateWaitForImages?: (session: string) => Promise<void>
}
function snapshotValue() {
  if (!ready || props.readOnly) return null
  let snapshot: Snapshot | null = null
  try {
    const read = (frame.value?.contentWindow as FrameWindow | null)?.codeyunPlateSnapshot
    snapshot = read ? read(session) : null
  } catch { return null } // Cross-origin or torn-down frame.
  return snapshot
}
async function waitForImages() {
  await (frame.value?.contentWindow as FrameWindow | null)?.codeyunPlateWaitForImages?.(session)
}
function pullSnapshot() {
  const snapshot = snapshotValue()
  if (snapshot) acceptChange(snapshot)
}
function requestSave() {
  pullSnapshot()
  emit('save')
}
function handleEditorKeydown(event: KeyboardEvent) {
  if (!props.markdown || !props.saveOnEnter || props.readOnly || event.defaultPrevented || event.key !== 'Enter'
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
onBeforeUnmount(() => setEditorRoot())
function snapshotMarkdown() {
  const snapshot = snapshotValue()
  if (snapshot?.loadId === loadId && typeof snapshot.markdown === 'string') return snapshot.markdown
}
function getMarkdown() {
  const markdown = snapshotMarkdown()
  if (markdown === undefined) throw new Error('正文编辑器尚未就绪')
  return markdown
}
function captureOnHide() { if (document.visibilityState !== 'visible') pullSnapshot() }
async function flush() {
  pullSnapshot()
  if (!ready) return
  return new Promise<void>((resolve, reject) => {
    const id = crypto.randomUUID()
    const timer = setTimeout(() => { flushes.delete(id); reject(new Error('正文保存确认超时')) }, 10000)
    flushes.set(id, { resolve, reject, timer })
    frame.value?.contentWindow?.postMessage({ channel, version: 1, session, type: 'flush', id }, location.origin)
  })
}
/** Apply inside the live Plate editor so normal history, drafts and saves own it. */
async function organize() {
  if (!ready || props.readOnly) throw new Error('请先打开可编辑的 Plate 正文')
  const id = crypto.randomUUID()
  return new Promise<{ changed: boolean; organized: number; skipped: number }>((resolve, reject) => {
    const timer = setTimeout(() => { organizations.delete(id); reject(new Error('文档整理确认超时')) }, 10000)
    organizations.set(id, { resolve, reject, timer, contentKey: props.contentKey ?? '', loadId })
    frame.value?.contentWindow?.postMessage({ channel, version: 1, session, type: 'organize', id, payload: { contentKey: props.contentKey ?? '', loadId } }, location.origin)
  })
}
/** The host entered edit mode: caret at the first block start once this editor is editable. */
function focus() {
  if (ready && !props.readOnly) post('focus')
  else focusPending = true
}
defineExpose({ flush, organize, focus, getMarkdown, snapshotMarkdown, pendingImages, waitForImages })
let ready = false, lastContent = '', loadId = 0, timer: ReturnType<typeof setTimeout>, focusPending = props.autoFocus === true
const latestLoads = new Map<string, number>()
function load(content = props.modelValue) {
  if (!ready) return
  try {
    const focus = focusPending && !props.readOnly
    if (focus) focusPending = false
    const body = props.markdown ? { markdown: content } : { value: readPlateContent(content) }
    lastContent = content
    latestLoads.set(props.contentKey ?? '', ++loadId)
    post('load', { ...body, readOnly: !!props.readOnly, contentKey: props.contentKey ?? '', loadId, focus,
      baseUrl: props.markdown ? location.href : undefined, hideToolbar: props.hideToolbar })
    error.value = ''
  } catch (reason) { error.value = String(reason) }
}
function onMessage(event: MessageEvent) {
  const message = event.data
  if (event.source !== frame.value?.contentWindow || event.origin !== location.origin || message?.channel !== channel || message.version !== 1 || message.session !== session) return
  if (message.type === 'ready') { clearTimeout(timer); ready = true; syncTheme(); syncAgentStatus(); syncImagePreviews(); load() }
  else if (message.type === 'presented' && (message.payload?.loadId ?? loadId) === loadId) {
    presented.value = true
    const root = frame.value?.contentDocument?.querySelector<HTMLElement>('[data-slate-editor="true"]')
    if (root) { setEditorRoot(root); emit('ready', root) }
  }
  else if (message.type === 'save-markdown' && props.markdown && !props.readOnly) {
    requestSave()
  }
  else if (message.type === 'cancel-markdown' && props.markdown && !props.readOnly) emit('cancel')
  else if (message.type === 'flushed') {
    const pending = flushes.get(message.id)
    if (pending) { clearTimeout(pending.timer); flushes.delete(message.id); pending.resolve() }
  }
  else if (message.type === 'organized') {
    const pending = organizations.get(message.id)
    if (!pending) return
    clearTimeout(pending.timer); organizations.delete(message.id)
    if (pending.contentKey !== (props.contentKey ?? '') || pending.loadId !== loadId) pending.reject(new Error('正文已切换，请重新整理'))
    else if (message.payload?.error) pending.reject(new Error(message.payload.error))
    else { pullSnapshot(); pending.resolve(message.payload) }
  }
  else if (message.type === 'agent-capability-request') void replyCapability()
  else if (message.type === 'submit-draft') void submitFromFrame(message.id, message.payload)
  else if (message.type === 'upload-image') void uploadFromFrame(message.id, message.payload)
  else if (message.type === 'image-upload-failed') ElMessage.error(imageUploadFailureMessage(message.payload?.reason))
  else if (message.type === 'error') error.value = String(message.payload?.message)
  else if (message.type === 'change') acceptChange(message.payload)
}
const post = (type: string, payload?: unknown, id?: string) => frame.value?.contentWindow?.postMessage({ channel, version: 1, session, type, id, payload }, location.origin)
function syncImagePreviews() {
  if (ready && props.imagePreviews) post('image-previews', props.imagePreviews)
}
watch(() => props.imagePreviews, syncImagePreviews)
/** null = could not be determined (network/backend restart); the frame then
 * offers a retry instead of treating it as a permission denial. */
async function replyCapability() {
  let canSubmit: boolean | null = false
  if (!props.readOnly && props.submitDraft && props.agentCapability) {
    try { canSubmit = await props.agentCapability() } catch { canSubmit = null }
  }
  post('agent-capability', { canSubmit: props.readOnly ? false : canSubmit })
}
/** The frame flushed its value before asking; pull it synchronously so the
 * host's save sees the exact draft blocks the server will verify. */
async function submitFromFrame(id: string, payload: (Omit<PlateDraftSubmission, 'sessionMode'> & { session?: string; contentKey?: string; loadId?: number }) | undefined) {
  try {
    if (props.readOnly || !props.submitDraft) throw new Error('当前正文不可提交')
    if (!payload?.conversationId || !payload.draftId || !Array.isArray(payload.blocks)) throw new Error('草稿格式无效')
    if ((payload.contentKey ?? '') !== (props.contentKey ?? '') || payload.loadId !== loadId) throw new Error('正文已切换，请重新提交')
    if (payload.executor !== 'cc' && payload.executor !== 'codex') throw new Error('请选择执行者')
    pullSnapshot()
    const result = await props.submitDraft({ conversationId: payload.conversationId, draftId: payload.draftId, executor: payload.executor, blocks: payload.blocks, ...(payload.session === 'new' ? { sessionMode: 'new' as const } : {}) })
    post('submit-result', result?.notice ? { ok: true, notice: result.notice } : { ok: true }, id)
  } catch (reason) {
    post('submit-result', { error: reason instanceof Error ? reason.message : String(reason) }, id)
  }
}
/** Frame images go to the shared attachment store (POST /upload/image); the value keeps only the URL. */
async function uploadFromFrame(id: string, payload: { dataUrl?: unknown } | undefined) {
  pendingImages.value += 1
  try {
    if (props.readOnly) throw new Error('当前正文为只读')
    post('image-uploaded', { url: await (props.imageUploader ?? uploadDataImage)(String(payload?.dataUrl ?? '')) }, id)
  } catch (reason) {
    post('image-uploaded', { error: reason instanceof Error ? reason.message : String(reason) }, id)
  } finally {
    pendingImages.value -= 1
  }
}
function acceptChange(payload: Snapshot | undefined) {
  if (error.value || !payload) return
  const key = payload.contentKey ?? ''
  if (latestLoads.get(key) !== payload.loadId) return
  const content = props.markdown ? payload.markdown : Array.isArray(payload.value) ? writePlateContent(payload.value) : undefined
  if (content === undefined) return
  // A queued edit belongs to the object that produced it, even after selection
  // changed. Never let it become the new object's model value.
  if (key !== (props.contentKey ?? '')) { emit('scoped-change', key, content); return }
  if (props.readOnly || payload.loadId !== loadId || content === lastContent) return
  lastContent = content
  emit('scoped-change', key, content)
  emit('update:modelValue', lastContent)
  emit('change', lastContent)
}
watch([() => props.contentKey, () => props.modelValue, () => props.readOnly], (value, old) => {
  if (value[0] !== old[0] || (value[1] !== old[1] && value[1] !== lastContent)) load()
  // PG intentionally does not echo its own edits back as modelValue. A mode
  // switch must retain the latest bridge value, rather than reload that stale prop.
  else if (value[2] !== old[2]) load(ready ? lastContent : props.modelValue)
  if (value[2] !== old[2] && ready) void replyCapability()
})
onMounted(() => {
  stopAgentStatus = subscribeDocumentAgentStatus(tasks => { agentStatuses = tasks; syncAgentStatus() })
  window.addEventListener('message', onMessage)
  // Capture phase: runs before bubbling page-hide handlers (useAutoSave), so
  // the final keystroke is part of the draft they persist.
  window.addEventListener('pagehide', pullSnapshot, true)
  window.addEventListener('beforeunload', pullSnapshot, true)
  document.addEventListener('visibilitychange', captureOnHide, true)
  themeObserver = new MutationObserver(syncTheme)
  for (let element: HTMLElement | null = frame.value ?? null; element; element = element.parentElement) themeObserver.observe(element, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
  timer = setTimeout(() => { error.value = 'Plate 编辑器尚未就绪，请刷新重试' }, 45000)
})
onBeforeUnmount(() => { for (const pending of organizations.values()) { clearTimeout(pending.timer); pending.reject(new Error('正文编辑器已关闭')) } organizations.clear(); themeObserver?.disconnect(); for (const pending of flushes.values()) { clearTimeout(pending.timer); pending.reject(new Error('正文编辑器已关闭')) } flushes.clear(); clearTimeout(timer); window.removeEventListener('message', onMessage); window.removeEventListener('pagehide', pullSnapshot, true); window.removeEventListener('beforeunload', pullSnapshot, true); document.removeEventListener('visibilitychange', captureOnHide, true) })
</script>
<template>
  <div class="plate-body-editor">
    <div v-if="error" role="alert" class="plate-error">{{ error }}</div>
    <iframe ref="frame" :src="src" title="Plate 正文编辑器" :class="{ blocked: !!error || !presented }" :aria-busy="!presented" allow="clipboard-read; clipboard-write" />
  </div>
</template>
<style scoped>
.plate-body-editor{display:flex;flex:1;flex-direction:column;min-height:var(--plate-editor-min-height,320px);min-width:0;height:100%;position:relative;background:var(--reader-content,var(--el-bg-color,#fff))}
iframe{border:0;width:100%;flex:1;min-height:var(--plate-editor-min-height,320px);background:transparent}.blocked{visibility:hidden}.plate-error{padding:16px;color:#b33}
</style>
