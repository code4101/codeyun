import api from '@/api'
import axios from 'axios'
import { createWorkspaceState } from '@/utils/workspaceState'
import type { PlateEditorHandle } from '@/components/rich-text/PlateEditor'
import type { Segment } from './transcriptParagraphs'
import { seekFragments } from './seekFragments'
import { transcriptSearch } from './transcriptSearch'
import { cueSeparator as joinCues } from './transcriptText'
import type { Keyframe } from './studyVideoTypes'
import type { SubtitleStage } from './subtitleStage'

type Cue = { id: string; start: number; end: number }
type Block = { id: string; kind: 'paragraph' | 'heading'; cueIds: string[] }
type MarkdownBlock = { id: string; kind: 'markdown'; cueIds: []; text: string }
type DraftCell = { id: string; kind: 'draft' }
type SubtitleDocument = { schema: string; sourceDigest: string; cues: Cue[]; blocks: (Block | MarkdownBlock)[] }
type BlockPart = Segment & { cueId: string; index: number }
type BlockView = Block & { number: number; start: number; end: number; parts: BlockPart[]; text: string; chunks: ReturnType<typeof transcriptSearch>; frames: Keyframe[] }
type CueBoundary = { offset: number; cueId: string }
type SubtitleCommand =
  | { action: 'set_block_text'; block_id: string; text: string }
  | { action: 'split_block'; block_id: string; cue_id: string; text: string }
  | { action: 'join_blocks'; block_id: string; target_block_id: string; text: string }
  | { action: 'insert_markdown'; before_block_id: string | null; text: string }
  | { action: 'set_markdown'; block_id: string; text: string }
  | { action: 'delete_markdown'; block_id: string }

export interface TranscriptProps {
  videoId: string
  segments: Segment[]
  subtitleStatus?: string
  subtitleStage?: SubtitleStage
  currentSentence: number
  currentFragment: number
  frames?: Keyframe[]
  editable?: boolean
  active?: boolean
  frameSave?: {
    busy: boolean
    saved: boolean
    error: string
    save: () => void
  }
  onSeek: (seconds: number) => void
  onDeleteFrame: (frame: Keyframe) => void
}

export { seekFragments }

export function transcriptStamp(seconds: number) {
  return `${Math.floor(seconds / 60).toString().padStart(2, '0')}:${Math.floor(seconds % 60).toString().padStart(2, '0')}`
}

function shiftCueBoundaries(previous: string, next: string, boundaries: CueBoundary[]) {
  if (previous === next || !boundaries.length) return boundaries
  let prefix = 0
  const limit = Math.min(previous.length, next.length)
  while (prefix < limit && previous[prefix] === next[prefix]) prefix += 1
  let suffix = 0
  while (suffix < previous.length - prefix && suffix < next.length - prefix
    && previous[previous.length - suffix - 1] === next[next.length - suffix - 1]) suffix += 1
  const from = prefix
  const to = previous.length - suffix
  const delta = next.length - previous.length
  const insertion = from === to
  const replacementLength = next.length - prefix - suffix
  const shifted: CueBoundary[] = []
  const seen = new Set<number>()
  for (const boundary of boundaries) {
    let offset: number
    if (insertion) offset = boundary.offset < from ? boundary.offset : boundary.offset + delta
    else if (boundary.offset <= from) offset = boundary.offset
    else if (boundary.offset >= to) offset = boundary.offset + delta
    else offset = from + Math.round((boundary.offset - from) / (to - from) * replacementLength)
    if (seen.has(offset)) continue
    seen.add(offset)
    shifted.push({ ...boundary, offset })
  }
  return shifted
}

export function createTranscriptController(initial: TranscriptProps) {
  const state = createWorkspaceState()
  const { cell: ref, computed, watch } = state
  const props = ref(initial)

  const requestScope = new AbortController()
  const { signal } = requestScope

  const mine = ref<Segment[]>([]), document = ref<SubtitleDocument | undefined>(undefined)
  const revision = ref(0), query = ref(''), follow = ref(true), status = ref(''), error = ref('')
  const loaded = ref(false), saving = ref(false)
  const rows = ref<HTMLElement | undefined>(undefined)
  const editMode = ref(false)
  const focus = ref<{ position: number } | null>(null)
  const editingBlock = ref(''), blockDraft = ref('')
  const noteDraft = ref<{ id?: string; before: string | null } | undefined>(undefined)
  const noteText = ref('')
  const noteEditor = ref<PlateEditorHandle | undefined>(undefined)
  function bindNoteEditor(editor: PlateEditorHandle | null) { noteEditor.value = editor ?? undefined }
  const noteBusy = ref(false)
  const sourceChanged = ref(false)
  const editingTranscript = computed(() => editMode.value || !!editingBlock.value || !!noteDraft.value || noteBusy.value || saving.value)
  const showGaps = computed(() => props.value.editable && editMode.value && loaded.value && !query.value.trim())
  let blockSaveTimer: ReturnType<typeof setTimeout> | undefined
  let blockBoundaries: CueBoundary[] = []
  let commandChain: Promise<unknown> = Promise.resolve()

  const source = computed(() => props.value.editable && loaded.value ? mine.value : props.value.segments)
  const cueIndex = computed(() => new Map((document.value?.cues || []).map((cue, index) => [cue.id, index])))
  function cueSeparator(parts: BlockPart[], index: number) {
    return joinCues(parts[index]?.text ?? '', parts[index + 1]?.text ?? '')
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
      block.frames = (props.value.frames || []).filter(frame => frame.time >= block.start && frame.time < limit)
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

  function applyPayload(data: { revision: number; segments: Segment[]; document: SubtitleDocument }) {
    revision.value = data.revision
    mine.value = data.segments
    document.value = data.document
    loaded.value = true
  }

  async function load(refresh = false) {
    if (!props.value.editable || signal.aborted) return
    const videoId = props.value.videoId
    if (!refresh) {
      loaded.value = false; editMode.value = false; editingBlock.value = ''; blockDraft.value = ''; focus.value = null
      blockBoundaries = []
      noteDraft.value = undefined; noteText.value = ''; status.value = ''; error.value = ''; mine.value = []; document.value = undefined
    }
    try {
      const { data } = await api.get(`/video-study/${encodeURIComponent(videoId)}/my-subtitles`, { signal })
      if (signal.aborted || videoId !== props.value.videoId) return
      if (refresh && editingTranscript.value) { sourceChanged.value = true; return }
      if (refresh && data.revision < revision.value) return
      applyPayload(data)
    } catch {
      if (!signal.aborted && videoId === props.value.videoId) error.value = '修订字幕加载失败'
    }
  }

  function enqueue(command: SubtitleCommand) {
    const videoId = props.value.videoId
    const run = commandChain.then(async () => {
      if (signal.aborted || videoId !== props.value.videoId) return
      saving.value = true; error.value = ''; status.value = '保存中…'
      try {
        const { data } = await api.post(`/video-study/${encodeURIComponent(videoId)}/my-subtitles/commands`, {
          revision: revision.value, command,
        }, { signal })
        if (!signal.aborted && videoId === props.value.videoId) { applyPayload(data); status.value = '已保存' }
        return data
      } catch (e) {
        if (!signal.aborted && videoId === props.value.videoId) {
          const detail = axios.isAxiosError(e) ? e.response?.data?.detail : undefined
          error.value = typeof detail === 'string' && detail || '保存失败，修改仍保留在当前窗口'
          status.value = ''
        }
        throw e
      } finally {
        saving.value = false
      }
    })
    commandChain = run.catch(() => undefined)
    return run
  }

  function clickSentence(start: number) {
    if (editMode.value) return
    const selection = rows.value?.ownerDocument.getSelection()
    if (selection && !selection.isCollapsed && rows.value &&
      (rows.value.contains(selection.anchorNode) || rows.value.contains(selection.focusNode))) return
    follow.value = true
    seek(start)
  }
  function stopFollowing() {
    if (!follow.value) return
    follow.value = false
    const container = rows.value
    if (container) container.scrollTo({ top: container.scrollTop, behavior: 'instant' })
  }
  function resumeFollowing() { follow.value = true; query.value = ''; followRequest.value += 1 }
  function scroll(active: boolean, force = false) {
    if (!follow.value || query.value || !active) return
    const sentence = rows.value?.querySelector<HTMLElement>('[data-active-fragment]')
    if (sentence && rows.value) {
      const container = rows.value.getBoundingClientRect(), bounds = sentence.getBoundingClientRect()
      const margin = Math.min(80, container.height * .18)
      if (!force && bounds.top >= container.top + margin && bounds.bottom <= container.bottom - margin) return
      const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      rows.value.scrollTo({ top: rows.value.scrollTop + bounds.top - container.top - container.height / 2 + bounds.height / 2, behavior: reducedMotion ? 'instant' : 'smooth' })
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
  function cueBoundaries(block: BlockView) {
    const boundaries: CueBoundary[] = []
    let offset = 0
    for (let index = 0; index < block.parts.length - 1; index += 1) {
      offset += block.parts[index]!.text.length + cueSeparator(block.parts, index).length
      boundaries.push({ offset, cueId: block.parts[index + 1]!.cueId })
    }
    return boundaries
  }
  function boundaryNearCaret(boundaries: CueBoundary[], value: string, caret: number) {
    let best: CueBoundary | undefined
    for (const boundary of boundaries) {
      const start = Math.min(boundary.offset, caret), end = Math.max(boundary.offset, caret)
      if (!/^[ \t\r\n]*$/.test(value.slice(start, end))) continue
      if (!best || Math.abs(boundary.offset - caret) < Math.abs(best.offset - caret)) best = boundary
    }
    return best
  }
  async function startBlockEdit(id: string, caret?: number) {
    if (!editMode.value || !props.value.editable || !loaded.value) return
    if (editingBlock.value === id) return
    if (editingBlock.value && !await finishBlockEdit(editingBlock.value)) return
    if (signal.aborted) return
    if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
    follow.value = false
    const text = blockText(id)
    const block = blockById(id)
    editingBlock.value = id; blockDraft.value = text
    blockBoundaries = block ? cueBoundaries(block) : []
    const position = caret === undefined ? text.length : Math.max(0, Math.min(caret, text.length))
    focus.value = { position }
  }
  let blockSave: { id: string; text: string; result: Promise<boolean> } | undefined
  async function flushBlockEdit(id: string) {
    if (editingBlock.value !== id || !document.value) return false
    if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
    const text = blockDraft.value
    if (blockSave?.id === id && blockSave.text === text) return blockSave.result
    if (!blockSave && text === blockText(id)) return true
    const result = enqueue({ action: 'set_block_text', block_id: id, text }).then(() => true, () => false)
    blockSave = { id, text, result }
    try { return await result }
    finally { if (blockSave?.result === result) blockSave = undefined }
  }
  async function finishBlockEdit(id: string) {
    if (editingBlock.value !== id) return true
    const text = blockDraft.value
    if (!await flushBlockEdit(id)) return false
    if (editingBlock.value === id && blockDraft.value === text) {
      editingBlock.value = ''; blockDraft.value = ''; focus.value = null
      blockBoundaries = []
    }
    return editingBlock.value !== id
  }
  function onBlockInput(text: string) {
    blockBoundaries = shiftCueBoundaries(blockDraft.value, text, blockBoundaries)
    blockDraft.value = text
    if (blockSaveTimer) clearTimeout(blockSaveTimer)
    const id = editingBlock.value
    blockSaveTimer = setTimeout(() => { void flushBlockEdit(id) }, 900)
  }
  async function blockKeydown(event: { key: string; currentTarget: HTMLTextAreaElement; preventDefault(): void }) {
    const id = editingBlock.value
    const block = id ? blockById(id) : undefined
    if (!id || !block) return
    if (event.key === 'Escape') {
      event.preventDefault()
      if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
      editingBlock.value = ''; blockDraft.value = ''; focus.value = null; blockBoundaries = []; return
    }
    const input = event.currentTarget
    if (event.key === 'Enter') {
      if (input.selectionStart !== input.selectionEnd) return
      const caret = input.selectionStart
      const beforeBreak = input.value.slice(0, caret).match(/\n[ \t\r]*$/)
      const afterBreak = input.value.slice(caret).match(/^[ \t\r]*\n/)
      if (!beforeBreak && !afterBreak) return
      event.preventDefault()
      const boundary = boundaryNearCaret(blockBoundaries, input.value, caret)
      if (!boundary) { status.value = '只能在完整句子的交界处用空行分段'; return }
      const start = beforeBreak ? caret - beforeBreak[0].length : caret
      const end = afterBreak ? caret + afterBreak[0].length : caret
      const text = input.value.slice(0, start) + input.value.slice(end)
      if (blockSaveTimer) { clearTimeout(blockSaveTimer); blockSaveTimer = undefined }
      try {
        const data = await enqueue({ action: 'split_block', block_id: id, cue_id: boundary.cueId, text })
        editingBlock.value = ''; blockDraft.value = ''; blockBoundaries = []; focus.value = null
        const blocks = (data as { document?: { blocks?: (Block | MarkdownBlock)[] } }).document?.blocks ?? []
        const next = blocks.find((candidate): candidate is Block => candidate.kind !== 'markdown'
          && candidate.cueIds.includes(boundary.cueId))
        if (next) await startBlockEdit(next.id, 0)
        status.value = '已按句边界拆分段落'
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
        editingBlock.value = ''; blockDraft.value = ''; blockBoundaries = []; focus.value = null
        await startBlockEdit(previous.id, blockText(previous.id).length)
        status.value = '已与上一段合并'
      } catch { /* Keep the draft open after a validation/save failure. */ }
    }
  }
  function editNote(before: string | null, note?: MarkdownBlock) {
    if (!editMode.value || !showGaps.value || noteDraft.value) return
    stopFollowing()
    noteText.value = note?.text ?? ''
    noteDraft.value = { id: note?.id, before }
  }
  function cancelNote() { if (!noteBusy.value) noteDraft.value = undefined }
  async function finishNote(remove = false): Promise<boolean> {
    const draft = noteDraft.value
    if (!draft || noteBusy.value) return false
    noteBusy.value = true
    try {
      if (remove) {
        if (!draft.id) return false
        if (draft !== noteDraft.value) return false
        await enqueue({ action: 'delete_markdown', block_id: draft.id })
      } else {
        const editor = noteEditor.value
        await editor?.flush()
        if (draft !== noteDraft.value) return false
        const text = editor?.snapshotMarkdown() ?? noteText.value
        if (text.trim()) {
          if (draft.id) await enqueue({ action: 'set_markdown', block_id: draft.id, text })
          else await enqueue({ action: 'insert_markdown', before_block_id: draft.before, text })
        } else if (draft.id) {
          error.value = 'Markdown 内容为空；要移除整块，请使用删除。'
          return false
        }
      }
      if (draft === noteDraft.value) noteDraft.value = undefined
      return noteDraft.value !== draft
    } catch {
      if (draft === noteDraft.value && !error.value) error.value = 'Markdown 保存失败，草稿仍保留。'
      return false
    } finally { noteBusy.value = false }
  }
  let modePending = false
  async function toggleEditMode() {
    if (modePending) return
    modePending = true
    try {
      if (!editMode.value) {
        if (!props.value.editable || !loaded.value) return
        editMode.value = true
        error.value = ''
        return
      }
      if (noteDraft.value && !await finishNote()) return
      if (editingBlock.value && !await finishBlockEdit(editingBlock.value)) return
      if (signal.aborted) return
      focus.value = null; blockBoundaries = []
      editMode.value = false
    } finally { modePending = false }
  }

  const frameMenu = ref<{ frame: Keyframe; x: number; y: number } | undefined>(undefined)
  const frameMenuRoot = ref<HTMLElement | undefined>(undefined)
  const frameMenuTheme = ref<Record<string, string>>({})
  const confirmDelete = ref(false)
  const followRequest = ref(0)
  let frameMenuTrigger: HTMLElement | null = null
  function closeFrameMenu() { frameMenu.value = undefined }
  function openFrameMenu(event: MouseEvent, frame: Keyframe) {
    stopFollowing()
    frameMenuTrigger = (event.target as HTMLElement).closest<HTMLElement>('.frame-image')
    const style = getComputedStyle(frameMenuTrigger || event.target as HTMLElement)
    frameMenuTheme.value = Object.fromEntries(['--reader-content', '--reader-text', '--reader-border', '--reader-hover'].map(name => [name, style.getPropertyValue(name).trim()]))
    frameMenu.value = { frame, x: Math.max(4, Math.min(event.clientX, innerWidth - 140)), y: Math.max(4, Math.min(event.clientY, innerHeight - 44)) }

  }
  function outsideFrameMenu(event: Event) { if (!frameMenuRoot.value?.contains(event.target as Node)) closeFrameMenu() }
  function frameMenuKey(event: KeyboardEvent) {
    if (frameMenu.value && ['PageUp', 'PageDown', 'Tab'].includes(event.key)) closeFrameMenu()
    if (event.key === 'Escape' && frameMenu.value) { event.preventDefault(); closeFrameMenu(); frameMenuTrigger?.focus({ preventScroll: true } ) }
  }
  function deleteMenuFrame() { const frame = frameMenu.value?.frame; closeFrameMenu(); if (frame) props.value.onDeleteFrame(frame) }

  function start() {
    window.addEventListener('pointerdown', outsideFrameMenu)
    window.addEventListener('keydown', frameMenuKey)
    window.addEventListener('resize', closeFrameMenu)
    window.addEventListener('wheel', closeFrameMenu, { passive: true, capture: true })
    window.addEventListener('touchmove', closeFrameMenu, { passive: true, capture: true })
    void load()
  }
  function dispose() {
    requestScope.abort()
    if (blockSaveTimer) clearTimeout(blockSaveTimer)
    window.removeEventListener('pointerdown', outsideFrameMenu)
    window.removeEventListener('keydown', frameMenuKey)
    window.removeEventListener('resize', closeFrameMenu)
    window.removeEventListener('wheel', closeFrameMenu, true)
    window.removeEventListener('touchmove', closeFrameMenu, true)
    state.dispose()
    listeners.clear()
  }

  watch(() => props.value.segments, segments => { if (segments.length && props.value.editable) sourceChanged.value = true })
  watch(() => sourceChanged.value && !editingTranscript.value, canRefresh => {
    if (canRefresh) { sourceChanged.value = false; void load(true) }
  })
  watch(query, () => { if (rows.value) rows.value.scrollTop = 0 })

  function seek(seconds: number) {
    if (editMode.value) return
    follow.value = true
    props.value.onSeek(seconds)
  }

  function requestDelete() {
    if (noteDraft.value?.id && !noteBusy.value) confirmDelete.value = true
  }

  function deleteNote(confirmed: boolean) {
    confirmDelete.value = false
    if (confirmed) void finishNote(true)
  }

  const view = computed(() => ({
    query: query.value, follow: follow.value, status: status.value, error: error.value,
    editMode: editMode.value, loaded: loaded.value, editingBlock: editingBlock.value, blockDraft: blockDraft.value,
    noteDraft: noteDraft.value, noteText: noteText.value, noteBusy: noteBusy.value, confirmDelete: confirmDelete.value,
    showGaps: showGaps.value, blockCount: blockViews.value.length, visibleCount: visible.value.length,
    source: source.value, cells: cells.value, focus: focus.value, followRequest: followRequest.value,
    frameMenu: frameMenu.value, frameMenuTheme: frameMenuTheme.value,
  }))
  const listeners = new Set<() => void>()
  let snapshot = view.value
  watch(view, next => {
    snapshot = next
    for (const listener of listeners) listener()
  }, { phase: 'afterRender' })

  return {
    start, dispose, update(next: TranscriptProps) {
      const previous = props.value
      if (previous.segments !== next.segments || previous.editable !== next.editable || previous.frames !== next.frames
        || previous.onSeek !== next.onSeek || previous.onDeleteFrame !== next.onDeleteFrame) props.value = next
      if (next.editable && !previous.editable) void load()
    },
    getSnapshot: () => snapshot,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    setRows(node: HTMLElement | null) { rows.value = node ?? undefined },
    setMenuRoot(node: HTMLElement | null) { frameMenuRoot.value = node ?? undefined },
    bindNoteEditor, load, seek, clickSentence, scroll, resumeFollowing, stopFollowing, cueSeparator,
    toggleEditMode,
    setQuery(value: string) { query.value = value },
    startBlockEdit, finishBlockEdit, onBlockInput, blockKeydown,
    editNote, cancelNote, finishNote, requestDelete, deleteNote,
    setNoteText(text: string) { noteText.value = text },
    openFrameMenu, deleteMenuFrame,
  }
}

export type TranscriptController = ReturnType<typeof createTranscriptController>
