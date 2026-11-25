<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import api from '@/api'
import PlateEditor from '@/components/VuePlateEditorHost'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import MarkdownRenderer from '@/components/rich-text/MarkdownRenderer.vue'
import type { Segment } from './transcriptParagraphs'
import { seekFragments } from './seekFragments'
import { transcriptSearch } from './transcriptSearch'
import type { Keyframe } from './studyVideoTypes'
import type { SubtitleStage } from './subtitleStage'

type Cue = { id: string; start: number; end: number }
type Block = { id: string; kind: 'paragraph' | 'heading'; cueIds: string[] }
type MarkdownBlock = { id: string; kind: 'markdown'; cueIds: []; text: string }
type DraftCell = { id: string; kind: 'draft' }
type SubtitleDocument = { schema: string; sourceDigest: string; cues: Cue[]; blocks: (Block | MarkdownBlock)[] }
type BlockPart = Segment & { cueId: string; index: number }
type BlockView = Block & { number: number; start: number; end: number; parts: BlockPart[]; text: string; chunks: ReturnType<typeof transcriptSearch>; frames: Keyframe[] }
type SubtitleCommand =
  | { action: 'set_block_text'; block_id: string; text: string }
  | { action: 'set_cue_text'; cue_id: string; text: string }
  | { action: 'split_block'; block_id: string; cue_id: string; text: string }
  | { action: 'join_blocks'; block_id: string; target_block_id: string; text: string }
  | { action: 'insert_markdown'; before_block_id: string | null; text: string }
  | { action: 'set_markdown'; block_id: string; text: string }
  | { action: 'delete_markdown'; block_id: string }

const props = defineProps<{ videoId: string; segments: Segment[]; subtitleStatus?: string; subtitleStage?: SubtitleStage; currentSentence: number; currentFragment: number; frames?: Keyframe[]; editable?: boolean; active?: boolean }>()
const emit = defineEmits<{ seek: [number]; deleteFrame: [Keyframe] }>()
const requestScope = new AbortController()
const { signal } = requestScope

const mine = ref<Segment[]>([]), document = ref<SubtitleDocument>()
const revision = ref(0), query = ref(''), follow = ref(true), status = ref(''), error = ref('')
const loaded = ref(false), saving = ref(false)
const rows = ref<HTMLElement>()
const editing = ref(-1), draft = ref('')
const editingBlock = ref(''), blockDraft = ref('')
const noteDraft = ref<{ id?: string; before: string | null; text: string }>()
const noteEditor = ref<PlateEditorHandle>()
function bindNoteEditor(editor: unknown) { noteEditor.value = (editor ?? undefined) as typeof noteEditor.value }
const noteBusy = ref(false)
const sourceChanged = ref(false)
const editingTranscript = computed(() => editing.value >= 0 || !!editingBlock.value || !!noteDraft.value || noteBusy.value || saving.value)
const showGaps = computed(() => props.editable && loaded.value && !query.value.trim())
let blockSaveTimer: ReturnType<typeof setTimeout> | undefined
let commandChain: Promise<unknown> = Promise.resolve()

const source = computed(() => props.editable && loaded.value ? mine.value : props.segments)
const cueIndex = computed(() => new Map((document.value?.cues || []).map((cue, index) => [cue.id, index])))
// Platform cues are timed fragments, often without punctuation. Keep a readable
// word boundary until contextual punctuation is ready; use real text for copying.
function cueSeparator(parts: BlockPart[], index: number) {
  const left = parts[index]?.text ?? '', right = parts[index + 1]?.text ?? ''
  return /[\p{L}\p{N}]$/u.test(left) && /^[\p{L}\p{N}]/u.test(right) ? ' ' : ''
}
const blockViews = computed<BlockView[]>(() => {
  if (!document.value) return []
  const view = document.value.blocks.filter((block): block is Block => block.kind !== 'markdown').map((block, index) => {
    const parts = block.cueIds.flatMap(cueId => {
      const index = cueIndex.value.get(cueId)
      if (index === undefined) return []
      const segment = source.value[index]
      if (!segment) return []
      return [{ ...segment, cueId, index }]
    })
    const first = parts[0]
    const last = parts[parts.length - 1]
    return { ...block, number: index + 1,
      start: first?.start ?? 0,
      end: last?.end ?? 0,
      parts, text: parts.map((part, j) => part.text + cueSeparator(parts, j)).join(''),
      chunks: transcriptSearch(parts.map(part => part.text), query.value), frames: [] as Keyframe[] }
  })
  // Keyframes follow the cue's position on the real timeline, even when the
  // user deliberately puts paragraphs into a different reading order.
  const chronological = [...view].sort((a, b) => a.start - b.start)
  chronological.forEach((block, index) => {
    const limit = chronological[index + 1]?.start ?? Infinity
    block.frames = (props.frames || []).filter(frame => frame.time >= block.start && frame.time < limit)
  })
  return view
})
const visible = computed(() => blockViews.value.filter(block => !query.value.trim() || block.chunks.some(chunks => chunks.some(chunk => chunk.match))))
const cells = computed<(BlockView | MarkdownBlock | DraftCell)[]>(() => {
  if (query.value.trim()) return visible.value
  const speech = new Map(blockViews.value.map(block => [block.id, block]))
  const cells: (BlockView | MarkdownBlock | DraftCell)[] = (document.value?.blocks ?? []).flatMap<BlockView | MarkdownBlock>(block => {
    if (block.kind === 'markdown') return [block]
    const view = speech.get(block.id)
    return view ? [view] : []
  })
  if (noteDraft.value) {
    const index = cells.findIndex(cell => cell.id === noteDraft.value?.before)
    cells.splice(index < 0 ? cells.length : index, 0, { id: 'markdown-draft', kind: 'draft' })
  }
  return cells
})

async function applyPayload(data: { revision: number; segments: Segment[]; document: SubtitleDocument }) {
  revision.value = data.revision
  mine.value = data.segments
  document.value = data.document
  loaded.value = true
}

async function load(refresh = false) {
  if (!props.editable || signal.aborted) return
  const videoId = props.videoId
  if (!refresh) {
    loaded.value = false; editing.value = -1; editingBlock.value = ''; status.value = ''; error.value = ''; mine.value = []; document.value = undefined
  }
  try {
    const { data } = await api.get(`/video-study/${encodeURIComponent(videoId)}/my-subtitles`, { signal })
    if (signal.aborted || videoId !== props.videoId) return
    if (refresh && editingTranscript.value) { sourceChanged.value = true; return }
    if (refresh && data.revision < revision.value) return
    await applyPayload(data)
  } catch {
    if (!signal.aborted && videoId === props.videoId) error.value = '修订字幕加载失败'
  }
}

function enqueue(command: SubtitleCommand) {
  const videoId = props.videoId
  const run = commandChain.then(async () => {
    if (signal.aborted || videoId !== props.videoId) return
    saving.value = true; error.value = ''; status.value = '保存中…'
    try {
      const { data } = await api.post(`/video-study/${encodeURIComponent(videoId)}/my-subtitles/commands`, {
        revision: revision.value, command,
      }, { signal })
      if (!signal.aborted && videoId === props.videoId) { await applyPayload(data); status.value = '已保存' }
      return data
    } catch (e: any) {
      if (!signal.aborted && videoId === props.videoId) { error.value = e.response?.data?.detail || '保存失败，修改仍保留在当前窗口'; status.value = '' }
      throw e
    } finally {
      saving.value = false
    }
  })
  commandChain = run.catch(() => undefined)
  return run
}

function stamp(t: number) { return `${Math.floor(t / 60).toString().padStart(2, '0')}:${Math.floor(t % 60).toString().padStart(2, '0')}` }
function clickSentence(start: number) {
  const selection = rows.value?.ownerDocument.getSelection()
  if (selection && !selection.isCollapsed && rows.value &&
    (rows.value.contains(selection.anchorNode) || rows.value.contains(selection.focusNode))) return
  follow.value = true
  emit('seek', start)
}
function stopFollowing() {
  if (!follow.value) return
  follow.value = false
  const container = rows.value
  if (container) container.scrollTo({ top: container.scrollTop, behavior: 'instant' })
}
function resumeFollowing() { follow.value = true; query.value = ''; void scroll(true) }
async function scroll(force = false) {
  await nextTick()
  if (!follow.value || query.value || props.active === false) return
  const sentence = rows.value?.querySelector<HTMLElement>('[data-active-fragment]')
  if (sentence && rows.value) {
    const container = rows.value.getBoundingClientRect(), bounds = sentence.getBoundingClientRect()
    const margin = Math.min(80, container.height * .18)
    if (!force && bounds.top >= container.top + margin && bounds.bottom <= container.bottom - margin) return
    const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    rows.value.scrollTo({ top: rows.value.scrollTop + bounds.top - container.top - container.height / 2 + bounds.height / 2, behavior: reducedMotion ? 'instant' : 'smooth' })
  }
}

async function editSentence(index: number) {
  if (!props.editable || !loaded.value || saving.value) return
  if (editingBlock.value) await finishBlockEdit(editingBlock.value)
  if (editing.value >= 0 && editing.value !== index) await commitSentence()
  follow.value = false
  editing.value = index; draft.value = source.value[index]!.text
  await nextTick()
  const input = rows.value?.querySelector<HTMLTextAreaElement>('.sentence-editor')
  input?.focus(); input?.select()
}
async function commitSentence() {
  const index = editing.value
  if (index < 0) return
  const text = draft.value
  editing.value = -1
  if (mine.value[index]?.text !== text) {
    try { await enqueue({ action: 'set_cue_text', cue_id: document.value!.cues[index]!.id, text }) }
    catch { /* The failed draft remains in the visible error state and can be retried by loading. */ }
  }
}

function blockById(id: string) { return blockViews.value.find(block => block.id === id) }
function blockText(id: string) { return blockViews.value.find(block => block.id === id)?.text || '' }
function previousBlock(id: string) {
  const blocks = document.value?.blocks || []
  const index = blocks.findIndex(block => block.id === id)
  const previous = index > 0 ? blocks[index - 1] : undefined
  return previous?.kind === 'markdown' ? undefined : previous
}
function cueBoundaryForCaret(block: Block, caret: number) {
  let offset = 0
  const boundaries: { offset: number; cueId: string }[] = []
  for (const cueId of block.cueIds) {
    offset += source.value[cueIndex.value.get(cueId)!]?.text.length || 0
    boundaries.push({ offset, cueId })
  }
  return boundaries.slice(0, -1).reduce<{ offset: number; cueId: string } | undefined>((best, row) =>
    !best || Math.abs(row.offset - caret) < Math.abs(best.offset - caret) ? row : best, undefined)
}
async function startBlockEdit(id: string, caret = 0) {
  if (!props.editable || !loaded.value) return
  if (editing.value >= 0) await commitSentence()
  if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
  follow.value = false
  editingBlock.value = id; blockDraft.value = blockText(id)
  await nextTick()
  const editor = rows.value?.querySelector<HTMLTextAreaElement>('.block-editor')
  editor?.focus()
  const position = Math.max(0, Math.min(caret || blockDraft.value.length, blockDraft.value.length))
  editor?.setSelectionRange(position, position)
}
async function flushBlockEdit(id: string) {
  if (editingBlock.value !== id || !document.value) return
  if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
  const text = blockDraft.value
  if (text === blockText(id)) return
  try { await enqueue({ action: 'set_block_text', block_id: id, text }) }
  catch { /* Preserve the textarea draft; the next input or blur retries. */ }
}
async function finishBlockEdit(id: string) {
  if (editingBlock.value !== id) return
  await flushBlockEdit(id)
  editingBlock.value = ''
}
function onBlockInput(event: Event) {
  blockDraft.value = (event.target as HTMLTextAreaElement).value
  if (blockSaveTimer) clearTimeout(blockSaveTimer)
  const id = editingBlock.value
  blockSaveTimer = setTimeout(() => { void flushBlockEdit(id) }, 900)
}
async function blockKeydown(event: KeyboardEvent) {
  const id = editingBlock.value
  const block = id ? blockById(id) : undefined
  if (!id || !block) return
  if (event.key === 'Escape') {
    event.preventDefault(); editingBlock.value = ''; blockDraft.value = ''; return
  }
  const input = event.currentTarget as HTMLTextAreaElement
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault()
    const boundary = cueBoundaryForCaret(block, input.selectionStart)
    if (!boundary) { status.value = '请把光标移到句子交界处再拆段'; return }
    if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
    try {
      await enqueue({ action: 'split_block', block_id: id, cue_id: boundary.cueId, text: blockDraft.value })
      editingBlock.value = ''; status.value = '已按句边界拆分段落'
    } catch { /* Keep the draft open after a validation/save failure. */ }
    return
  }
  if (event.key === 'Backspace' && input.selectionStart === 0 && input.selectionEnd === 0) {
    const previous = previousBlock(id)
    if (!previous) return
    event.preventDefault()
    if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
    try {
      await enqueue({ action: 'join_blocks', block_id: id, target_block_id: previous.id, text: blockDraft.value })
      editingBlock.value = ''
      await startBlockEdit(previous.id, blockText(previous.id).length)
      status.value = '已与上一段合并'
    } catch { /* Keep the draft open after a validation/save failure. */ }
  }
}
function editNote(before: string | null, note?: MarkdownBlock) {
  if (!showGaps.value || noteDraft.value) return
  stopFollowing()
  noteDraft.value = { id: note?.id, before, text: note?.text ?? '' }
}
function cancelNote() { if (!noteBusy.value) noteDraft.value = undefined }
async function finishNote(remove = false) {
  const draft = noteDraft.value
  if (!draft || noteBusy.value) return
  noteBusy.value = true
  try {
    if (remove) {
      if (!draft.id) return
      try { await ElMessageBox.confirm('删除这块 Markdown？', '删除 Markdown', { type: 'warning' }) }
      catch { return }
      if (draft !== noteDraft.value) return
      await enqueue({ action: 'delete_markdown', block_id: draft.id })
    } else {
      const editor = noteEditor.value
      await editor?.flush()
      if (draft !== noteDraft.value) return
      const text = editor?.snapshotMarkdown() ?? draft.text
      if (text.trim()) {
        if (draft.id) await enqueue({ action: 'set_markdown', block_id: draft.id, text })
        else await enqueue({ action: 'insert_markdown', before_block_id: draft.before, text })
      } else if (draft.id) {
        error.value = 'Markdown 内容为空；要移除整块，请使用删除。'
        return
      }
    }
    if (draft === noteDraft.value) noteDraft.value = undefined
  } catch {
    if (draft === noteDraft.value && !error.value) error.value = 'Markdown 保存失败，草稿仍保留。'
  } finally { noteBusy.value = false }
}

const frameMenu = ref<{ frame: Keyframe; x: number; y: number }>()
const frameMenuRoot = ref<HTMLElement>()
const frameMenuTheme = ref<Record<string, string>>({})
let frameMenuTrigger: HTMLElement | null = null
function closeFrameMenu() { frameMenu.value = undefined }
async function openFrameMenu(event: MouseEvent, frame: Keyframe) {
  stopFollowing()
  frameMenuTrigger = (event.target as HTMLElement).closest<HTMLElement>('.frame-image')
  const style = getComputedStyle(frameMenuTrigger || event.target as HTMLElement)
  frameMenuTheme.value = Object.fromEntries(['--reader-content', '--reader-text', '--reader-border', '--reader-hover'].map(name => [name, style.getPropertyValue(name).trim()]))
  frameMenu.value = { frame, x: Math.max(4, Math.min(event.clientX, innerWidth - 140)), y: Math.max(4, Math.min(event.clientY, innerHeight - 44)) }
  await nextTick()
  const bounds = frameMenuRoot.value?.getBoundingClientRect()
  if (bounds && frameMenu.value) {
    frameMenu.value.x = Math.max(4, Math.min(frameMenu.value.x, innerWidth - bounds.width - 4))
    frameMenu.value.y = Math.max(4, Math.min(frameMenu.value.y, innerHeight - bounds.height - 4))
    frameMenuRoot.value?.querySelector<HTMLButtonElement>('button')?.focus({ preventScroll: true })
  }
}
function outsideFrameMenu(event: Event) { if (!frameMenuRoot.value?.contains(event.target as Node)) closeFrameMenu() }
function frameMenuKey(event: KeyboardEvent) {
  if (frameMenu.value && ['PageUp', 'PageDown', 'Tab'].includes(event.key)) closeFrameMenu()
  if (event.key === 'Escape' && frameMenu.value) { event.preventDefault(); closeFrameMenu(); frameMenuTrigger?.focus({ preventScroll: true } ) }
}
function deleteMenuFrame() { const frame = frameMenu.value?.frame; closeFrameMenu(); if (frame) emit('deleteFrame', frame) }

onMounted(() => {
  window.addEventListener('pointerdown', outsideFrameMenu)
  window.addEventListener('keydown', frameMenuKey)
  window.addEventListener('resize', closeFrameMenu)
  window.addEventListener('wheel', closeFrameMenu, { passive: true, capture: true })
  window.addEventListener('touchmove', closeFrameMenu, { passive: true, capture: true })
  void load()
})
onBeforeUnmount(() => {
  requestScope.abort()
  if (blockSaveTimer) clearTimeout(blockSaveTimer)
  window.removeEventListener('pointerdown', outsideFrameMenu)
  window.removeEventListener('keydown', frameMenuKey)
  window.removeEventListener('resize', closeFrameMenu)
  window.removeEventListener('wheel', closeFrameMenu, true)
  window.removeEventListener('touchmove', closeFrameMenu, true)
})
watch(() => props.videoId, () => { closeFrameMenu(); noteDraft.value = undefined; void load() })
watch(() => props.segments, segments => { if (segments.length && props.editable) sourceChanged.value = true })
watch(() => sourceChanged.value && !editingTranscript.value, canRefresh => {
  if (canRefresh) { sourceChanged.value = false; void load(true) }
})
watch([() => props.currentSentence, () => props.currentFragment, () => props.active], () => { if (follow.value && !query.value && props.active !== false) void scroll() })
watch(query, () => { if (rows.value) rows.value.scrollTop = 0 })
</script>

<template>
  <section class="transcript-tool" :class="{ 'transcript-provisional':subtitleStage==='provisional' }">
    <div class="toolbar"><input v-model="query" :disabled="!!noteDraft" type="search" placeholder="搜索字幕…" aria-label="搜索字幕"></div>
    <div class="toolbar"><small><span v-if="blockViews.length">{{ blockViews.length }} 段 · </span><span v-if="blockViews.length && subtitleStage==='provisional'">初稿，待画面校验 · </span>{{ editable ? '双击段落连续编辑 · 右键句子单句编辑' : '点击片段定位播放' }} {{ status }}</small><button @click="resumeFollowing">{{ follow ? '跟随播放中' : '回到播放位置' }}</button></div>
    <p v-if="error" role="alert">{{ error }} <button @click="load()">重新加载</button></p>
    <div ref="rows" class="rows" @wheel.passive="stopFollowing" @touchstart.passive="stopFollowing" @pointerdown.self="stopFollowing" @selectstart="stopFollowing">
      <template v-for="s in cells" :key="s.id">
      <button v-if="showGaps && s.kind !== 'draft'" :disabled="!!noteDraft" class="cell-gap" aria-label="在此插入 Markdown" @click="editNote(s.id)"><span>＋ Markdown</span></button>
      <template v-if="s.kind === 'draft'">
        <div v-if="noteDraft" class="markdown-cell note-editor" @keydown.esc.stop="cancelNote">
          <PlateEditor :ref="bindNoteEditor" v-model="noteDraft.text" markdown auto-focus hide-toolbar @save="finishNote()" @cancel="cancelNote" />
          <div class="note-actions"><button :disabled="noteBusy" @click="finishNote()">完成</button><button :disabled="noteBusy" @click="cancelNote">取消</button><button v-if="noteDraft.id" :disabled="noteBusy" @click="finishNote(true)">删除</button></div>
        </div>
      </template>
      <div v-else-if="s.kind === 'markdown'" v-show="noteDraft?.id !== s.id" class="markdown-cell" @dblclick="editNote(s.id, s)" @keydown.enter.self.prevent="editNote(s.id, s)" :tabindex="editable ? 0 : undefined">
        <MarkdownRenderer :markdown="s.text" />
      </div>
      <div v-else :data-index="s.number - 1" class="subtitle-row">
        <div class="paragraph-meta">
          <span class="paragraph-number">第 {{ s.number }} 段</span>
          <button class="time" :aria-label="`跳转到 ${stamp(s.start)}`" @click="follow = true; emit('seek', s.start)">{{ stamp(s.start) }}</button>
        </div>
        <div class="paragraph-text" @dblclick.stop="startBlockEdit(s.id)">
          <textarea v-if="editingBlock === s.id" class="block-editor" :value="blockDraft" rows="4" aria-label="编辑字幕段落" @input="onBlockInput" @blur="finishBlockEdit(s.id)" @keydown="blockKeydown" />
          <template v-else>
            <template v-for="(part, j) in s.parts" :key="part.cueId">
              <textarea v-if="editing === part.index" v-model="draft" class="sentence-editor" rows="3" aria-label="编辑此句字幕" maxlength="5000" @click.stop @blur="commitSentence" @keydown.ctrl.enter.prevent.stop="commitSentence" @keydown.esc.prevent.stop="editing = -1" />
              <span v-else class="sentence" :data-sentence="part.index" v-context-menu.prevent.stop="() => editSentence(part.index)"><span v-for="fragment in seekFragments(part, source[part.index]!, s.chunks[j] || [])" :key="fragment.from" class="seek-fragment" :class="{ 'fragment-active': currentSentence === part.index && currentFragment >= 0 && (part.text !== source[part.index]!.text || currentFragment === fragment.from) }" :data-active-fragment="currentSentence === part.index && currentFragment >= 0 && (part.text !== source[part.index]!.text || currentFragment === fragment.from) ? 'true' : undefined" role="button" tabindex="0" :data-start="fragment.start" :aria-label="`从 ${stamp(fragment.start)} 播放：${fragment.chunks.map(chunk => chunk.text).join('')}`" @click.stop="clickSentence(fragment.start)" @keydown.enter.stop="clickSentence(fragment.start)" @keydown.space.prevent.stop="clickSentence(fragment.start)"><template v-for="(chunk, k) in fragment.chunks" :key="k"><mark v-if="chunk.match" class="search-match">{{ chunk.text }}</mark><template v-else>{{ chunk.text }}</template></template></span></span>
              {{ cueSeparator(s.parts, j) }}
            </template>
            <figure v-for="frame in s.frames" :key="frame.id" class="transcript-frame">
              <button class="frame-image" v-context-menu.prevent.stop="(event: MouseEvent) => openFrameMenu(event, frame)" :aria-label="`播放 ${stamp(frame.time)} 保存的画面`" @click="follow = true; emit('seek', frame.time)" @keydown.delete.prevent.stop="emit('deleteFrame', frame)"><img :src="frame.image_url" :alt="`视频画面 ${stamp(frame.time)}`" loading="lazy"><span>{{ stamp(frame.time) }}</span></button>
            </figure>
          </template>
        </div>
      </div>
      </template>
      <button v-if="showGaps" :disabled="!!noteDraft" class="cell-gap" aria-label="在文末插入 Markdown" @click="editNote(null)"><span>＋ Markdown</span></button>
      <p v-if="!visible.length">{{ segments.length ? (query.trim() ? '没有匹配的字幕' : '字幕段落为空') : subtitleStatus === 'failed' ? '字幕暂未获取成功，可继续播放；重新导入此视频可重试' : '字幕后台补齐中，可先播放视频' }}</p>
    </div>
    <Teleport to="body">
      <div v-if="frameMenu" ref="frameMenuRoot" class="frame-context-menu" role="menu" @keydown.up.prevent @keydown.down.prevent @keydown.home.prevent @keydown.end.prevent aria-label="图片菜单" :style="{ ...frameMenuTheme, left: frameMenu.x + 'px', top: frameMenu.y + 'px' }" @contextmenu.prevent>
        <button role="menuitem" @click="deleteMenuFrame">删除图片</button>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.transcript-provisional .paragraph-text { color: var(--reader-muted); }
.frame-context-menu{position:fixed;z-index:10000;width:max-content;max-width:calc(100vw - 8px);box-sizing:border-box;padding:4px;border:1px solid var(--reader-border,#dce1e8);border-radius:5px;background:var(--reader-content,#fff);color:var(--reader-text,#273447);box-shadow:0 4px 16px #0002;font-size:13px}.frame-context-menu button{display:block;white-space:nowrap;padding:6px 12px;color:inherit}.frame-context-menu button:hover,.frame-context-menu button:focus-visible{background:var(--reader-hover,#edf2fa);outline:none}
.transcript-frame{margin:10px 0 4px;max-width:420px}.frame-image{display:block;position:relative;width:100%;padding:0;overflow:hidden;border-radius:4px;background:#101418}.frame-image img{display:block;width:100%;height:auto}.frame-image span{position:absolute;right:6px;bottom:5px;padding:1px 5px;border-radius:3px;background:#000b;color:#fff;font:11px/1.6 sans-serif;font-variant-numeric:tabular-nums}.frame-image:focus-visible{outline:2px solid var(--reader-link);outline-offset:2px}
.transcript-tool{display:flex;flex-direction:column;flex:1;min-height:0;height:100%;color:var(--reader-text)}.toolbar{display:flex;align-items:center;gap:8px;padding:7px 10px;font-size:12px}.toolbar small{flex:1;color:var(--reader-muted)}input{flex:1;min-width:0;padding:6px;border:1px solid var(--reader-border);background:var(--reader-content);color:inherit}button{border:0;background:transparent;color:var(--reader-link,#46746e);cursor:pointer;font:inherit}.rows{position:relative;flex:1;min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;padding:4px}.subtitle-row{display:flex;align-items:baseline;gap:10px;padding:4px 9px;line-height:1.95;font-size:14px}.paragraph-meta{flex:none;display:flex;flex-direction:column;align-items:flex-end;min-width:5ch;line-height:1.7;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}.paragraph-number{white-space:nowrap}.paragraph-meta .time{padding:0;line-height:1.7}.paragraph-text{flex:1;min-width:0;cursor:text;white-space:pre-wrap;overflow-wrap:anywhere;text-align:justify}.block-editor,.sentence-editor{display:block;width:100%;box-sizing:border-box;font:inherit;line-height:inherit;color:inherit;background:var(--reader-content);border:1px solid var(--reader-border);border-radius:3px;padding:5px 7px;resize:vertical}.block-editor{min-height:6em}.sentence-editor{min-width:16em}.sentence{user-select:text;-webkit-user-select:text;cursor:text;border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}.seek-fragment{border-radius:3px;box-decoration-break:clone;-webkit-box-decoration-break:clone}.seek-fragment:hover,.seek-fragment:focus-visible{background:var(--reader-active,#dbeafe);color:var(--reader-active-text,#1f5fbe);box-shadow:inset 0 -2px currentColor;outline:none}.seek-fragment.fragment-active{background:var(--reader-hover);color:var(--reader-link,#46746e)}.search-match{background:#ffe08a;color:#352900;border-radius:2px;padding:0;box-decoration-break:clone;-webkit-box-decoration-break:clone}.time{flex:none;font-size:11px;color:var(--reader-muted);font-variant-numeric:tabular-nums}p{padding:8px;color:var(--reader-muted);font-size:12px}
.cell-gap{display:flex;align-items:center;gap:6px;width:calc(100% - 18px);height:15px;margin:0 9px;padding:0 0 0 calc(5ch + 10px);box-sizing:border-box;font-size:11px;text-align:left}
.cell-gap span{opacity:0}.cell-gap:enabled:hover span,.cell-gap:focus-visible span{opacity:1}.cell-gap:enabled:hover::after,.cell-gap:focus-visible::after{content:'';height:1px;flex:1;background:var(--reader-border)}.cell-gap:disabled{cursor:default}
.markdown-cell{min-width:0;margin:4px 9px 4px calc(19px + 5ch);overflow-wrap:anywhere;font-size:14px}.markdown-cell:focus-visible{outline:1px solid var(--reader-link);outline-offset:2px}
.note-editor{--plate-editor-min-height:120px;border:1px solid var(--reader-border);border-radius:4px;padding:4px}.note-actions{display:flex;justify-content:flex-end;gap:6px;font-size:12px;padding:4px}.note-actions button:disabled{opacity:.45;cursor:default}
</style>
