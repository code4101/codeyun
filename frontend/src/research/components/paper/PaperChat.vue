<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, provide, ref, watch } from 'vue'
import ChatView from '@lingnet/chat/ChatView.vue'
import SessionPicker from '@lingnet/SessionPicker.vue'
import { API_KEY, createApi, type ChatInfo, type Session } from '@lingnet/api'
import { http, readStoredToken } from '@/research/api/http'
import { splitQuotes, threadsOf, type QuoteThread } from './paperThreads'
import type { MessageActionRequest } from '@lingnet/chat/messageActions'
import type { FaqDraft, FaqSource } from './paperFaq'

/** 读论文时右侧的会话：就是灵网的会话（cc / cx、模型、资源、权限都在输入框底栏选），工作目录是这篇论文的目录，
 *  目录里的 CLAUDE.md / AGENTS.md 交代背景、paper.md 是全文（后端 paper_chat.py 准备）。
 *  在 scope 圈定的论文正文里选中文字，浮出「引用」，挂到输入框上方作为这次提问的上下文（ChatView.addQuote）。灵网会话只有超管能用，别人不显示。 */
/** to：给了就把会话放进这个元素（论文工作台右侧「AI 对话」面板，铺满面板，开合由工作台管）；为 null 是面板收着 */
const props = defineProps<{ paper: string; scope: string; to?: HTMLElement | null; canAttach?: boolean }>()
const emit = defineEmits<{ saveFaq: [draft: FaqDraft]; attach: [draft: FaqDraft, dragging: boolean]; attachDragEnd: [] }>()
const messageActions = computed(() => [
  { id: 'paper-faq', label: '存入 FAQ', shortLabel: '存', description: '将这条问答收录到当前论文的 FAQ，可整理后保存。', inline: true },
  ...(props.canAttach ? [{ id: 'paper-attach', label: '附到正文', shortLabel: '附', description: '拖到正文段落即可关联；也可点击后选择段落。', inline: true, draggable: true }] : []),
])
function messageDraft(request: MessageActionRequest): FaqDraft {
  const original = request.question?.text || ''
  const question = splitQuotes(original)?.question || original
  return {
    question: question || request.item.text.split('\n')[0]?.slice(0, 120) || '讲解', answer: request.item.text, evidence: '',
    source: { ai: cur.value.ai, session: cur.value.id || '', message_id: request.item.mid || '', question_message_id: request.question?.mid || '' },
  }
}
function onMessageAction(request: MessageActionRequest) {
  if (request.action === 'paper-faq') emit('saveFaq', messageDraft(request))
  else if (request.action === 'paper-attach') emit('attach', messageDraft(request), false)
}
function onMessageDrag(request: MessageActionRequest | null) {
  if (!request) emit('attachDragEnd')
  else if (request.action === 'paper-attach') emit('attach', messageDraft(request), true)
}
const open = defineModel<boolean>('open', { default: true })

const api = createApi({ http, authHeaders: () => ({ Authorization: `Bearer ${readStoredToken()}` }) })
provide(API_KEY, api)

const cwd = ref('')
const backends = ref<ChatInfo[]>([])
/** 灵网列表与刚收到 ID、尚未进入列表的新会话分开保存；后者让标题从第一刻就可见。 */
const activeSessions = ref<Session[]>([])
const historySessions = ref<Session[]>([])
const pendingSessions = ref<Session[]>([])
const sessionKey = (s: Pick<Session, 'ai' | 'id'>) => `${s.ai}/${s.id}`
const groups = computed(() => {
  const pending = new Map(pendingSessions.value.map(s => [sessionKey(s), s]))
  const mergePending = (items: Session[]) => {
    const rows = items.map(s => {
      const local = pending.get(sessionKey(s))
      return local && (!s.name || s.name === s.id) ? { ...s, name: local.name } : s
    })
    const seen = new Set(rows.map(sessionKey))
    return [...pendingSessions.value.filter(s => !seen.has(sessionKey(s))), ...rows].sort((a, b) => b.updated_at - a.updated_at)
  }
  const active = mergePending(activeSessions.value)
  const seen = new Set(active.map(sessionKey))
  const history = mergePending(historySessions.value).filter(s => !seen.has(sessionKey(s)))
  return [
    { key: 'live', label: '进行中', items: active },
    { key: 'history', label: '历史', items: history },
  ].filter(g => g.items.length)
})
/** 当前会话；id 为 null 是在这个 AI 下新建 */
const cur = ref<{ ai: string; id: string | null }>({ ai: 'claude-code', id: null })
const info = computed(() => backends.value.find(b => b.id === cur.value.ai) ?? backends.value.find(b => b.available))
const view = ref<InstanceType<typeof ChatView> | null>(null)
/** 手动切会话、新建时才重建对话；新会话拿到 id 不重建（同灵网会话页），否则进行中的那轮会重复显示 */
const gen = ref(0)
const AI_KEY = 'codeyun.paperChat.ai'
/** 每篇论文记住上次看的会话（ai/id，新建的空会话记 ai/），刷新后回到它 */
const curKey = () => `codeyun.paperChat.session.${props.paper}`
function remember() {
  try { localStorage.setItem(curKey(), `${cur.value.ai}/${cur.value.id ?? ''}`) } catch { /* 无痕窗口 */ }
}
function recalled(): { ai: string; id: string | null } | null {
  let v: string | null = null
  try { v = localStorage.getItem(curKey()) } catch { /* 无痕窗口 */ }
  if (!v) return null
  const [ai, id] = [v.slice(0, v.indexOf('/')), v.slice(v.indexOf('/') + 1)]
  if (!backends.value.some(b => b.id === ai)) return null
  if (!id) return { ai, id: null }
  return groups.value.some(g => g.items.some(s => s.ai === ai && s.id === id)) ? { ai, id } : null
}

/** 这篇论文目录下的会话，分进行中、历史两组（同灵网会话下拉），各按最近更新排 */
async function loadSessions() {
  if (!cwd.value) return
  const [live, old] = await Promise.all([api.sessions().catch(() => null), api.sessionHistory(0, 50, cwd.value).catch(() => null)])
  const mine = (list: Session[] = []) => list.filter(s => s.cwd === cwd.value).sort((a, b) => b.updated_at - a.updated_at)
  activeSessions.value = mine([...(live?.web ?? []), ...(live?.terminal ?? [])])
  historySessions.value = mine(old?.items)
  const server = new Map([...activeSessions.value, ...historySessions.value].map(s => [sessionKey(s), s]))
  pendingSessions.value = pendingSessions.value.filter(local => {
    const remote = server.get(sessionKey(local))
    return !remote || !remote.name || remote.name === remote.id
  })
}
function rememberSession(id: string, ai: string, title?: string) {
  const key = `${ai}/${id}`
  const existing = pendingSessions.value.find(s => sessionKey(s) === key)
  const next: Session = existing ? { ...existing, name: title || existing.name, updated_at: Date.now() } : {
    ai: ai as Session['ai'], id, group: 'web', name: title || '未命名会话', cwd: cwd.value,
    updated_at: Date.now(), status: 'busy', run_id: null, pid: null, control: false,
  }
  pendingSessions.value = [next, ...pendingSessions.value.filter(s => sessionKey(s) !== key)]
}
/** 这篇论文各会话里的引用提问（正文里标对话图标）：会话列表变了就重新扫一遍全部记录 */
const threads = ref<QuoteThread[]>([])
let scan = 0
async function loadThreads() {
  const n = ++scan
  const all = groups.value.flatMap(g => g.items)
  const got = await Promise.all(all.map(async s => {
    try {
      let page = await api.chatItems(s.ai, s.id)
      const items = [...page.items]
      for (let k = 0; page.start > 0 && k < 20; k++) { page = await api.chatItems(s.ai, s.id, page.start); items.unshift(...page.items) }
      return threadsOf(s.ai, s.id, s.name || '', items)
    } catch { return [] }
  }))
  if (n === scan) threads.value = got.flat()
}
watch(groups, () => void loadThreads())
/** 正文里点对话图标「在对话中打开」：切到那个会话、打开面板 */
function openThread(t: QuoteThread) { pick(t.ai, t.session); open.value = true }
function openSource(source: FaqSource) { pick(source.ai, source.session); open.value = true }
async function load() {
  cwd.value = ''; activeSessions.value = []; historySessions.value = []; pendingSessions.value = []
  try {
    const [w, b] = await Promise.all([
      http.post<{ cwd: string }>(`/paper-research/papers/${props.paper}/chat/workdir`, {}, { timeout: 30_000 }),
      api.chatBackends(),
    ])
    backends.value = b
    cwd.value = w.data.cwd
  } catch { return }  // 不是超管或论文没有全文：不显示会话
  let preferred = 'claude-code'
  try { preferred = localStorage.getItem(AI_KEY) || preferred } catch { /* 无痕窗口 */ }
  await loadSessions()
  const available = backends.value.filter(b => b.available)
  const ai = available.some(b => b.id === preferred) ? preferred : available[0]?.id || preferred
  const last = groups.value[0]?.items[0]
  // 只恢复这篇论文上次的会话；没有就按用户上次选的 AI 新建。不能用目录里最近的
  // 另一个 AI 会话覆盖选择，否则保存了 Codex 仍会显示成 Claude Code。
  cur.value = recalled() ?? (last?.ai === ai ? { ai, id: last.id } : { ai, id: null })
  gen.value++
}
watch(() => props.paper, load)
onMounted(load)

function startNew(ai: string) {
  cur.value = { ai, id: null }; gen.value++; remember()
  try { localStorage.setItem(AI_KEY, ai) } catch { /* 无痕窗口 */ }
}
function pick(ai: string, id: string) { cur.value = { ai, id: id || null }; gen.value++; remember() }
function onSession(id: string, source: { ai: string; id: string }, initialTitle?: string) {
  const ai = backends.value.some(b => b.id === source.ai) ? source.ai : cur.value.ai
  cur.value = { ai, id }
  rememberSession(id, ai, initialTitle)
  remember(); void loadSessions()
}

// 在论文正文里选中文字：浮出「引用」，点了作为一条引用挂到输入框上方（可挂多条），标上出自哪一节
const sel = ref<{ text: string; source: string; x: number; y: number } | null>(null)
const firstLine = (el: Element | null | undefined) => (el as HTMLElement | null)?.innerText.trim().split('\n')[0] ?? ''
/** 出处：所在章节标题（取当前显示语言），在图表注里再带上图表号；PDF 版取页码 */
function sourceOf(el: Element) {
  const block = el.closest('article > *')
  if (!block) { const page = el.closest('[data-n]')?.getAttribute('data-n'); return page ? `第 ${Number(page) + 1} 页` : '' }
  let h: Element | null = block.classList.contains('h') ? block : block.previousElementSibling
  while (h && !h.classList.contains('h') && !h.classList.contains('title')) h = h.previousElementSibling
  const heading = h?.classList.contains('h') ? firstLine(h.querySelector('.zh') ?? h) : ''
  const tag = block.tagName === 'FIGURE' ? block.querySelector('figcaption b')?.textContent?.trim() ?? '' : ''
  return [heading, tag].filter(Boolean).join(' · ')
}
function onMouseUp(e: MouseEvent) {
  if ((e.target as HTMLElement).closest?.('.ask-sel')) return
  setTimeout(checkSel)
}
// 触屏选字没有 mouseup：选区停止变化 400ms 后再看
let selTimer = 0
function onSelChange() {
  if (!window.matchMedia('(hover: none)').matches) return
  clearTimeout(selTimer)
  selTimer = window.setTimeout(checkSel, 400)
}
function checkSel() {
  {
    const s = window.getSelection()
    const text = s?.toString().trim() ?? ''
    const node = s?.rangeCount ? s.getRangeAt(0).commonAncestorContainer : null
    const el = node && (node.nodeType === 1 ? node as Element : node.parentElement)
    // 网页版论文（.paper）有自己的选字工具条（高亮 / 笔记 / 引用），这里只管 PDF 版
    if (!text || text.length < 2 || !el?.closest(props.scope) || el.closest('.paper')) { sel.value = null; return }
    const r = s!.getRangeAt(0).getBoundingClientRect()
    sel.value = { text, source: sourceOf(el), x: Math.max(8, Math.min(r.right, window.innerWidth - 80)), y: Math.min(r.bottom + 6, window.innerHeight - 44) }
  }
}
/** 外部（网页版论文的工具条）交来的引用 */
/** 面板收着时先打开，等对话挂上（工作台面板打开要多渲染一两轮）再交给它 */
async function shown() {
  open.value = true
  for (let i = 0; i < 40 && !view.value; i++) await new Promise(r => setTimeout(r, 25))
  return view.value
}
async function quote(text: string, el: Element) {
  (await shown())?.addQuote({ text: text.slice(0, 4000), source: sourceOf(el) })
}
defineExpose({ quote, threads, openThread, openSource, available: computed(() => !!cwd.value && !!info.value) })
async function quoteSel() {
  if (!sel.value) return
  const { text, source } = sel.value
  sel.value = null
  window.getSelection()?.removeAllRanges()
  ;(await shown())?.addQuote({ text: text.slice(0, 4000), source })
}
// 高度贴着屏幕可见区，底部给全站右下角的对话按钮留位
const panel = ref<HTMLElement | null>(null)
const height = ref(600)
function fit() {
  const top = panel.value?.parentElement?.getBoundingClientRect().top ?? 8
  height.value = Math.max(360, window.innerHeight - Math.max(top, 8) - 80)
}
const hideSel = () => { sel.value = null; fit() }
onMounted(() => {
  window.addEventListener('resize', fit); nextTick(fit)
  document.addEventListener('mouseup', onMouseUp); document.addEventListener('selectionchange', onSelChange); document.addEventListener('scroll', hideSel, { capture: true, passive: true })
})
onBeforeUnmount(() => {
  window.removeEventListener('resize', fit)
  document.removeEventListener('mouseup', onMouseUp); document.removeEventListener('selectionchange', onSelChange); document.removeEventListener('scroll', hideSel, { capture: true })
})
watch([open, cwd], () => nextTick(fit))
</script>

<template>
  <template v-if="cwd && info">
    <button v-if="!open && to === undefined" type="button" class="tab" title="讨论这篇论文" @click="open = true">讨论</button>
    <Teleport v-else-if="to !== null && (open || to !== undefined)" :to="to || 'body'" :disabled="to === undefined">
      <aside ref="panel" class="chat" :class="{ pane: to !== undefined }" :style="to === undefined ? { height: `${height}px` } : undefined">
        <header>
          <SessionPicker
            :groups="groups" :value="cur.id ? `${cur.ai}/${cur.id}` : ''" :backends="backends" :new-ai="cur.ai"
            @pick="pick" @new="startNew"
          >
            <button v-if="to === undefined" type="button" class="icon" title="收起" @click="open = false">›</button>
          </SessionPicker>
        </header>
        <div class="view">
          <ChatView
            ref="view" :key="gen" :info="info" :session-id="cur.id" :cwd="cwd" embedded
            :message-actions="messageActions" @message-action="onMessageAction" @message-action-drag="onMessageDrag"
            @session="onSession" @changed="loadSessions"
          />
        </div>
      </aside>
    </Teleport>
    <button v-if="sel" type="button" class="ask-sel" :style="{ left: `${sel.x}px`, top: `${sel.y}px` }" @mousedown.prevent @click="quoteSel">引用</button>
  </template>
</template>

<style scoped>
.tab { position: sticky; top: 8px; align-self: start; writing-mode: vertical-rl; padding: 10px 4px; border: 1px solid #d1d5db; border-radius: 6px; background: #fff; color: #374151; font-size: 13px; cursor: pointer; }
.tab:hover { border-color: #2563eb; color: #1d4ed8; }
.chat { position: sticky; top: 8px; align-self: start; display: flex; flex-direction: column; overflow: hidden; border: 1px solid #e5e7eb; border-radius: 8px; background: #fff; }
.chat.pane { position: static; flex: 1; align-self: stretch; width: 100%; min-width: 0; min-height: 0; box-sizing: border-box; border: 0; border-radius: 0; container-type: inline-size; }
header { padding: 6px; border-bottom: 1px solid #f3f4f6; }
.icon { padding: 2px 6px; border: 0; background: none; color: #6b7280; font-size: 15px; cursor: pointer; }
.icon:hover { color: #111827; }
.view { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.view > :deep(*) { flex: 1; min-height: 0; }
/* 侧栏宽度由工作台决定；配置控件按实际栏宽换行，不以内容固有宽度撑开消息区。 */
@container (max-width: 520px) {
  .view :deep(.elx-x-sender__prefix), .view :deep(.model-picks) { flex-wrap: wrap; }
}
.ask-sel { position: fixed; z-index: 30; padding: 2px 10px; touch-action: manipulation; border: 1px solid #2563eb; border-radius: 4px; background: #2563eb; color: #fff; font-size: 12.5px; cursor: pointer; box-shadow: 0 2px 8px rgb(0 0 0 / 15%); }
@media (hover: none) { .ask-sel { padding: 6px 14px; font-size: 14px; } }
/* 内容区放不下两栏：会话从右侧滑出盖在论文上；手机宽度改成底部弹层。停靠在工作台右栏里的（.pane）跟栏宽走，不套这两条 */
@container detail (max-width: 1300px) {
  .tab { position: fixed; top: auto; right: 16px; bottom: 24px; z-index: 40; writing-mode: horizontal-tb; padding: 8px 14px; border-color: #2563eb; border-radius: 18px; color: #1d4ed8; box-shadow: 0 2px 10px rgb(0 0 0 / 15%); }
  .chat:not(.pane) { position: fixed; top: 0; right: 0; bottom: 0; width: min(480px, 100vw); height: auto !important; z-index: 2001; border-radius: 12px 0 0 12px; box-shadow: -4px 0 16px rgb(0 0 0 / 0.15); }
}
@container detail (max-width: 760px) {
  .icon { font-size: 18px; transform: rotate(90deg); }
  .chat:not(.pane) { inset: auto 0 0 0; width: auto; height: 70vh !important; border-radius: 12px 12px 0 0; box-shadow: 0 -4px 16px rgb(0 0 0 / 0.15); }
}
</style>
