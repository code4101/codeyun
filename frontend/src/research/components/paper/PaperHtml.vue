<script setup lang="ts">
import { computed, defineAsyncComponent, nextTick, onBeforeUnmount, onMounted, onUpdated, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { errorMessage, http } from '@/research/api/http'
import PaperImg, { type ImgOcr } from './PaperImg.vue'
import PaperHead, { type PaperMeta } from './PaperHead.vue'
import PaperBadges from './PaperBadges.vue'
import JumpTrail, { type Hop } from './JumpTrail.vue'
import ScrollRuler from './ScrollRuler.vue'
import { squash, type QuoteThread } from './paperThreads'
import { badgesHtml, type PaperMetrics } from './paperBadges'
import { paperAppearance } from './paperAppearance'
import { anchorOf, paint, stripe, unpaint, type Highlight } from './highlights'
import { localizeAuthorNames } from './authorNames'
import { usePaperAttachments } from './usePaperAttachments'
import type { FaqDraft, FaqSource } from './paperFaq'
import { MESSAGE_ACTION_MIME } from '@lingnet/chat/messageActions'
const PaperExplanation = defineAsyncComponent(() => import('./PaperExplanation.vue'))
/** 问答浮层只在用户点开某段引用时出现；随它加载 Markdown 渲染器，网页正文首屏不背这部分成本。 */
const QaPop = defineAsyncComponent(() => import('./QaPop.vue'))

/** 论文网页版中英对照：数据可由 arXiv HTML 拆块或本地 PDF 版面解析生成（paper_html.py / pdf_html.py → /papers/<id>/html）。
 * 「英文」「中文」两个开关：只开中文（点段落展开原文）、两个都开即对照（每段左英右中同一行）、只开英文（点段落展开译文），按浏览器记住。
 * 左侧目录跟随滚动；引用 [12] 悬停看文献的中文标题和摘要（paper_refs.py → /papers/<id>/refs），点了在新标签读原文（站内 PDF，没下到就开出处）；图表编号互链。 */
/** refBase：文献阅读页地址前缀（…/<榜>），缺省取当前 /paper 地址的上一级；在文献页里显示别的榜的论文时由外层给 */
/** tocTo：给了就把目录传送进这个元素（论文工作台的左侧「目录」面板），没给（undefined）就排在正文左边 */
const props = defineProps<{ paper: string; pdfUrl?: string; meta?: PaperMeta | null; canQuote?: boolean; refBase?: string; tocTo?: HTMLElement | null; threads?: QuoteThread[]; attachmentDraft?: FaqDraft | null; attachmentDragging?: boolean }>()
/** 选中文字点「引用」：交给外层挂到会话输入框上 */
const emit = defineEmits<{ quote: [text: string, el: Element]; openThread: [t: QuoteThread]; ready: []; attachmentDone: []; openSource: [source: FaqSource] }>()
const attachments = usePaperAttachments(() => props.paper)
const targetBlock = ref('')
let attachmentScroll = 0
let attachmentSpeed = 0
function stopAttachmentScroll() { cancelAnimationFrame(attachmentScroll); attachmentScroll = 0; attachmentSpeed = 0 }
function attachmentTarget(event: Event): HTMLElement | null {
  return event.target instanceof Element ? event.target.closest<HTMLElement>('article > .p[id], article > .h[id], article > figure[id]') : null
}
async function attachAt(block: string) {
  const draft = props.attachmentDraft
  if (!draft || attachments.busy.value) return
  targetBlock.value = ''
  stopAttachmentScroll()
  if (await attachments.attach(draft, block)) emit('attachmentDone')
}
function pickAttachment(event: MouseEvent) {
  if (!props.attachmentDraft || props.attachmentDragging) return
  const target = attachmentTarget(event)
  if (!target) return
  event.preventDefault(); event.stopImmediatePropagation()
  void attachAt(target.id)
}
function scrollForAttachment() {
  attachmentScroll = 0
  if (!props.attachmentDraft || !attachmentSpeed) return
  scrollerEl()?.scrollBy(0, attachmentSpeed)
  attachmentScroll = requestAnimationFrame(scrollForAttachment)
}
function overAttachment(event: DragEvent) {
  if (!props.attachmentDraft || !event.dataTransfer?.types.includes(MESSAGE_ACTION_MIME)) return
  event.preventDefault(); event.dataTransfer.dropEffect = 'copy'
  targetBlock.value = attachmentTarget(event)?.id || ''
  const box = scrollerEl()?.getBoundingClientRect()
  if (box) {
    attachmentSpeed = event.clientY < box.top + 70 ? -12 : event.clientY > box.bottom - 70 ? 12 : 0
    if (!attachmentScroll && attachmentSpeed) attachmentScroll = requestAnimationFrame(scrollForAttachment)
  }
}
function dropAttachment(event: DragEvent) {
  if (!props.attachmentDraft || !event.dataTransfer?.types.includes(MESSAGE_ACTION_MIME)) return
  event.preventDefault(); event.stopPropagation(); stopAttachmentScroll()
  const target = attachmentTarget(event)
  if (target) void attachAt(target.id)
}
function leaveAttachment(event: DragEvent) {
  if (!(event.relatedTarget instanceof Node) || !(event.currentTarget as HTMLElement).contains(event.relatedTarget)) { targetBlock.value = ''; stopAttachmentScroll() }
}
function cancelAttachment(event: KeyboardEvent) { if (event.key === 'Escape' && props.attachmentDraft) emit('attachmentDone') }
watch(() => props.attachmentDraft, value => { if (!value) { targetBlock.value = ''; stopAttachmentScroll() } })
onMounted(() => document.addEventListener('keydown', cancelAttachment))
onBeforeUnmount(() => { stopAttachmentScroll(); document.removeEventListener('keydown', cancelAttachment) })

interface Block {
  id: string; t: 'title' | 'h' | 'p' | 'fig' | 'table' | 'eq' | 'ref'
  en?: string; zh?: string | null; level?: number; li?: boolean; imgs?: string[]; svgs?: string[]; codes?: string[]
  html?: string; html_zh?: string | null; text?: string; ocr?: Record<string, ImgOcr>; tag?: string; box?: string
  pdf?: { pageIndex: number; bbox: unknown }
}
interface RefInfo { n: number; title?: string; title_zh?: string; authors?: string; year?: number; venue?: string; abstract?: string; abstract_zh?: string; url?: string; pdf?: string; paper?: string; metrics?: PaperMetrics | null }
interface Doc { arxiv: string; url: string; affiliations?: string[]; author_groups?: string[]; footnotes_zh?: Record<string, string>; blocks: Block[] }

const doc = ref<Doc | null>(null)
const error = ref('')
// The title and venue use one classification and publication-year shade.
const titleAppearance = computed(() => paperAppearance(props.meta?.metrics, props.meta?.venue, props.meta?.published))
type Mode = 'zh' | 'both' | 'en'
/** 显示语言：「英文」「中文」两个开关，都开就是对照；至少留一个开着 */
const LANGS = [['en', '英文'], ['zh', '中文']] as const
const langOn = (l: 'en' | 'zh') => mode.value === 'both' || mode.value === l
function toggleLang(l: 'en' | 'zh') {
  if (mode.value === 'both') mode.value = l === 'en' ? 'zh' : 'en'
  else if (mode.value !== l) mode.value = 'both'
}
const KEY = 'codeyun.paperReader.mode.zh-default'
const mode = ref<Mode>((() => { try { return (localStorage.getItem(KEY) as Mode) || 'zh' } catch { return 'zh' } })())
watch(mode, m => { try { localStorage.setItem(KEY, m) } catch { /* 无痕窗口 */ } })
const opened = ref(new Set<string>())  // 单语模式下点开了另一种语言的段落
const toggle = (id: string) => {
  const s = new Set(opened.value)
  if (s.has(id)) s.delete(id); else s.add(id)
  opened.value = s
}

const refInfo = ref<Record<string, RefInfo>>({})
// 网页标题用论文标题（同参考文献页 RefPaper）：中文、对照显示中文题目，英文模式显示原题
watch([doc, mode], () => {
  const t = doc.value?.blocks.find(b => b.t === 'title')
  const text = (t ? (mode.value === 'en' ? t.en : zhOf(t)) : '')?.replace(/<[^>]+>/g, '').replace(/\s+/g, ' ').trim()
  if (text) document.title = text
})
let loadId = 0
let refsLoadedFor = -1
let refsPendingFor = -1
let refsPromise: Promise<void> | null = null
let deferredMetadataTimer = 0
/** 引用卡片按需读取。首屏先只取正文，避免 54 KB（压缩后）的参考文献元数据挤占公网回源带宽。 */
function ensureRefs(id = loadId): Promise<void> {
  if (id !== loadId || refsLoadedFor === id) return Promise.resolve()
  if (refsPendingFor === id && refsPromise) return refsPromise
  const paper = encodeURIComponent(props.paper)
  refsPendingFor = id
  refsPromise = http.get<Record<string, RefInfo>>(
    `/paper-research/papers/${paper}/refs`,
    { timeout: 30_000 },
  ).then(r => {
    if (id !== loadId) return
    refInfo.value = r.data
    refsLoadedFor = id
    const key = tip.value?.ref
    if (key && tip.value) tip.value = { ...tip.value, html: refTip(key) }
  }).catch(() => {
    // 参考文献是正文的增强信息；失败时保留已渲染正文和引用原文，不让整页报错。
  }).finally(() => {
    if (refsPendingFor === id) { refsPendingFor = -1; refsPromise = null }
  })
  return refsPromise
}
/** 正文显示后再预取增强数据；悬停或点引用会立即触发，不必等定时器。 */
function scheduleDeferredMetadata(id: number) {
  clearTimeout(deferredMetadataTimer)
  deferredMetadataTimer = window.setTimeout(() => {
    if (id !== loadId) return
    void Promise.allSettled([loadHls(), ensureRefs(id)])
  }, 1_000)
}
async function load() {
  const id = ++loadId
  const paper = encodeURIComponent(props.paper)
  clearTimeout(deferredMetadataTimer)
  refsPendingFor = -1; refsPromise = null
  doc.value = null; error.value = ''; refInfo.value = {}
  try {
    const loaded = (await http.get<Doc>(
      `/paper-research/papers/${paper}/html`,
      { timeout: 30_000 },
    )).data
    if (id !== loadId) return
    doc.value = loaded
    void nextTick(() => { restorePos(); emit('ready'); scheduleDeferredMetadata(id) })
  } catch (e) {
    if (id === loadId) { error.value = errorMessage(e); emit('ready') }
  }
}
watch(() => props.paper, load)
onMounted(() => { void load() })

const body = computed(() => doc.value?.blocks.filter(b => b.t !== 'ref') ?? [])
const refs = computed(() => doc.value?.blocks.filter(b => b.t === 'ref') ?? [])
// 论文里的方框（tcolorbox）拆成了几段，同一 box 的段落连成一个框：首段画上边、末段画下边
const boxEdge = computed(() => {
  const m = new Map<string, string>(), bs = body.value
  bs.forEach((b, i) => { if (b.box) m.set(b.id, `box${bs[i - 1]?.box === b.box ? '' : ' box-top'}${bs[i + 1]?.box === b.box ? '' : ' box-end'}`) })
  return m
})
const refMap = computed(() => new Map(refs.value.map(r => [r.id, r.en ?? ''])))
// 文献原文：正好是论文库里的一篇（refs 带 paper）就开那篇的阅读页；下到 PDF 的开站内文献页（<refBase>/ref/<序号>）；否则开出处网址
const route = useRoute()
const router = useRouter()
function refLink(id: string) {
  const r = refInfo.value[id]
  if (r?.paper) return router.resolve(`/paper-research/papers/${r.paper}`).href
  if (r?.pdf) return router.resolve(`${props.refBase ?? route.path.replace(/\/paper\/?$/, '')}/ref/${r.n}`).href
  return r?.url || ''
}
const esc = (t: string) => t.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]!)
// 译名后面括号里重复的英文原题去掉（原题另起一行显示）
const zhTitle = (r: RefInfo) => (r.title_zh || '').replace(/[（(]([^（）()]*)[）)]\s*$/, (m, en: string) => en.trim().toLowerCase() === (r.title || '').trim().toLowerCase() ? '' : m).trim()
function refAppearance(id: string) {
  const r = refInfo.value[id]
  return paperAppearance(r?.metrics, r?.venue, r?.year)
}
/** Decorate the original author/year links after rendering without rewriting citation text or anchors. */
function paintCitations() {
  for (const a of paperEl.value?.querySelectorAll<HTMLAnchorElement>('a[href^="#bib"]') ?? []) {
    const id = decodeURIComponent(a.getAttribute('href')!.slice(1))
    const appearance = refAppearance(id)
    a.style.setProperty('color', appearance.color, 'important')
    a.dataset.paperGroup = appearance.group
    // 引用已有自定义卡片，避免浏览器原生提示再叠一层。
    a.removeAttribute('title')
  }
}
function refTip(id: string) {
  const r = refInfo.value[id]
  const appearance = refAppearance(id)
  const wrap = (html: string) => `<div class="paper-ref-card" style="color:${appearance.color}">${html}</div>`
  if (mode.value === 'en' || !r?.title_zh) return wrap((refMap.value.get(id) ?? '') + badgesHtml(r?.metrics))
  const src = [r.authors, r.venue, r.year].filter(Boolean).join(' · ')
  const link = refLink(id)
  const open = link ? `<a href="${esc(link)}" target="_blank" rel="noopener">${r.pdf || r.paper ? '读原文' : '打开出处'}</a>` : ''
  return wrap(`<b>[${r.n}] ${esc(zhTitle(r))}</b><div class="t-en">${esc(r.title || '')}</div>${src ? `<div class="t-src">${esc(src)}</div>` : ''}${badgesHtml(r.metrics)}`
    + `<div class="t-abs">${esc(r.abstract_zh || r.abstract || '暂无公开摘要')}</div>` + (open ? `<div class="t-open">${open}</div>` : ''))
}
const toc = computed(() => body.value.filter(b => b.t === 'h'))
// 目录是标题树（各级都在）：子节默认收起，读到哪节自动展开它的各级上级；点三角可手动开合
const tocParent = computed(() => {
  const m = new Map<string, string>(); const stack: Block[] = []
  for (const h of toc.value) {
    while (stack.length && (stack[stack.length - 1].level ?? 9) >= (h.level ?? 9)) stack.pop()
    if (stack.length) m.set(h.id, stack[stack.length - 1].id)
    stack.push(h)
  }
  return m
})
const hasKids = computed(() => new Set(tocParent.value.values()))
/** 当前章节及它的各级上级 */
const currentPath = computed(() => { const s = new Set<string>(); for (let id: string | undefined = current.value; id; id = tocParent.value.get(id)) s.add(id); return s })
const tocOpen = ref(new Map<string, boolean>())
// 高亮模式独立记录手动折叠，默认全部展开，避免影响全文的目录状态。
const highlightTocOpen = ref(new Map<string, boolean>())
const isOpen = (id: string) => highlightsOnly.value ? (highlightTocOpen.value.get(id) ?? true) : (tocOpen.value.get(id) ?? currentPath.value.has(id))
function toggleToc(id: string) {
  const state = highlightsOnly.value ? highlightTocOpen : tocOpen
  state.value = new Map(state.value).set(id, !isOpen(id))
}
const tocShown = computed(() => toc.value.filter(h => { if (highlightsOnly.value && !excerptIds.value.has(h.id)) return false; for (let p = tocParent.value.get(h.id); p; p = tocParent.value.get(p)) if (!isOpen(p)) return false; return true }))
/** 目录缩进按在树里的深度（有的论文标题级别会跳级） */
const tocDepth = computed(() => { const m = new Map<string, number>(); for (const h of toc.value) { const p = tocParent.value.get(h.id); m.set(h.id, p ? (m.get(p) ?? 0) + 1 : 0) } return m })
const assetUrl = (src: string) => `/paper-research/papers/${props.paper}/html/assets/${src}`
// 只装饰中文一侧；按元信息更新整批缓存，避免每次渲染反复解析 HTML。
const localizedZh = computed(() => new Map((doc.value?.blocks ?? []).map(b => [
  b.id, localizeAuthorNames(b.zh || b.en || '', props.meta?.people?.authors ?? {}),
])))
const zhOf = (b: Block) => localizedZh.value.get(b.id) ?? b.zh ?? b.en ?? ''

// 表格里的图在 html 里是相对地址：改成带登录态取回的本地地址，进入视口才取
const blobs: string[] = []
const lazy = new IntersectionObserver(es => es.forEach(async e => {
  if (!e.isIntersecting) return
  const img = e.target as HTMLImageElement
  lazy.unobserve(img)
  try {
    const url = URL.createObjectURL((await http.get<Blob>(assetUrl(img.dataset.src!), { responseType: 'blob', timeout: 30_000 })).data)
    blobs.push(url); img.src = url
  } catch { /* 图缺了就留空 */ }
}), { rootMargin: '800px 0px' })
const vAuthImgs = (el: HTMLElement) => el.querySelectorAll<HTMLImageElement>('img[src]:not([src^="blob:"])').forEach(img => {
  img.dataset.src = img.getAttribute('src')!
  img.removeAttribute('src'); img.alt = ''
  lazy.observe(img)
})
onBeforeUnmount(() => { lazy.disconnect(); blobs.forEach(URL.revokeObjectURL) })

// 目录高亮当前章节
const current = ref('')
// 滚动容器不一定是 window，捕获阶段监听所有滚动
let ticking = false
function spy() {
  if (ticking) return
  ticking = true
  requestAnimationFrame(() => {
    ticking = false
    let id = toc.value[0]?.id ?? ''
    const line = scrollerTop() + 120
    for (const h of toc.value) {
      const el = document.getElementById(h.id)
      if (el && el.getBoundingClientRect().top < line) id = h.id; else if (el) break
    }
    current.value = id
  })
}
/** 正文所在滚动容器的顶边（工作台里正文自己滚，不是整页滚） */
function scrollerEl(): HTMLElement | null {
  for (let p = paperEl.value?.parentElement; p; p = p.parentElement) if (/auto|scroll/.test(getComputedStyle(p).overflowY)) return p
  return null
}
function scrollerTop() { const p = scrollerEl(); return p ? Math.max(0, p.getBoundingClientRect().top) : 0 }
onMounted(() => document.addEventListener('scroll', spy, { capture: true, passive: true }))
onBeforeUnmount(() => document.removeEventListener('scroll', spy, { capture: true }))
// 引用提问：被引用过的原文所在块旁标对话图标（个数），点开看提问和 AI 回复（QaPop）
const blockText = computed(() => new Map(body.value.map(b => [b.id, squash([b.en, b.zh, b.html, b.html_zh].filter(Boolean).join(''))])))
const threadsAt = computed(() => {
  const m = new Map<string, QuoteThread[]>()
  for (const t of props.threads ?? []) {
    const ids = new Set<string>()
    for (const q of t.quotes) {
      const k = squash(q.text)
      // 原文整段找不到（选区跨了公式、引用号等）就用开头、结尾各 24 个字找
      for (const probe of [k, k.slice(0, 24), k.slice(-24)]) {
        if (probe.length < 6) continue
        const hit = body.value.find(b => blockText.value.get(b.id)?.includes(probe))
        if (hit) { ids.add(hit.id); break }
      }
    }
    for (const id of ids) m.set(id, [...(m.get(id) ?? []), t])
  }
  return m
})
const qa = ref<{ id: string; x: number; y: number } | null>(null)
function openQa(id: string, e: MouseEvent) {
  const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
  qa.value = qa.value?.id === id ? null : { id, x: Math.max(8, Math.min(r.right - 480, window.innerWidth - 488)), y: Math.max(8, Math.min(r.bottom + 6, window.innerHeight - Math.min(640, window.innerHeight * 0.7) - 8)) }  // 浮层最高 min(70vh, 640)，放不下就往上挪
}
// 阅读位置：每篇按「屏幕顶上是哪一块、读进这块多少像素」记在浏览器里，刷新后回到那里。
// 不记像素位置：图片进视口才加载，版面会一路变长；恢复后版面还在变就继续对准那一块，用户自己一动就停
const POS_KEY = () => `codehub.paperPos.${props.paper}${highlightsOnly.value ? '.highlights' : ''}`
let restoring = false
let posTimer = 0
function topBlock(sc: HTMLElement) {
  const top = sc.getBoundingClientRect().top
  for (const el of paperEl.value?.querySelectorAll<HTMLElement>('article > [id]') ?? []) {
    const r = el.getBoundingClientRect()
    if (r.bottom > top + 8) return { id: el.id, off: Math.round(top - r.top) }
  }
  return null
}
function savePos() {
  if (restoring) return
  clearTimeout(posTimer)
  posTimer = window.setTimeout(() => {
    const sc = scrollerEl()
    if (!sc) return
    const at = sc.scrollTop < 40 ? null : topBlock(sc)  // 在开头就不记，下次从头读
    try { if (at) localStorage.setItem(POS_KEY(), JSON.stringify(at)); else localStorage.removeItem(POS_KEY()) } catch { /* 无痕窗口 */ }
  }, 300)
}
function restorePos() {
  let at: { id: string; off: number } | null = null
  try { at = JSON.parse(localStorage.getItem(POS_KEY()) || 'null') } catch { /* 无痕窗口 */ }
  const sc = scrollerEl()
  if (!at || !sc) return
  const aim = () => { const el = document.getElementById(at!.id); if (el) sc.scrollTop += el.getBoundingClientRect().top - sc.getBoundingClientRect().top + at!.off }
  restoring = true
  aim()
  // 之后 4 秒里版面一变（图片陆续加载）就再对准；用户滚轮、触摸、按键就停下
  const art = paperEl.value?.querySelector('article')
  const ro = new ResizeObserver(() => aim())
  if (art) ro.observe(art)
  const stop = () => { ro.disconnect(); restoring = false; for (const ev of ['wheel', 'touchstart', 'keydown', 'mousedown'] as const) window.removeEventListener(ev, stop, true) }
  for (const ev of ['wheel', 'touchstart', 'keydown', 'mousedown'] as const) window.addEventListener(ev, stop, { capture: true, passive: true })
  setTimeout(stop, 4000)
}
onMounted(() => document.addEventListener('scroll', savePos, { capture: true, passive: true }))
onBeforeUnmount(() => { document.removeEventListener('scroll', savePos, { capture: true }); clearTimeout(posTimer) })
// 跳转足迹：点正文里的站内链接跳走时记下出发点，「↩ 返回」和滚动条标记可一路退回（JumpTrail）
const trail = ref<Hop[]>([])
const scroller = ref<HTMLElement | null>(null)
const headText = (id: string) => { const h = toc.value.find(x => x.id === id); return h ? ((mode.value === 'en' ? h.en : zhOf(h) || h.en) || '').replace(/<[^>]+>/g, '') : '开头' }
function hop(a: HTMLElement, target: string) {
  const sc = scrollerEl()
  if (!sc) return
  scroller.value = sc
  trail.value = [...trail.value, { el: a, off: a.getBoundingClientRect().top - sc.getBoundingClientRect().top, scroll: sc.scrollTop,
    from: headText(current.value), to: (a.textContent || '').trim() || headText(target), target }]
}
/** 自己滚回出发点（出发的链接先离开过屏幕、又重新出现在屏幕里）就去掉这一步，足迹清空后「返回」按钮消失；链式跳转逐步往回清 */
function dropReturned() {
  const sc = scroller.value
  if (!sc || !trail.value.length) return
  const r = sc.getBoundingClientRect()
  const seen = (h: Hop) => {
    if (!h.el.isConnected) return Math.abs(sc.scrollTop - h.scroll) < sc.clientHeight / 2 // 中英切换后链接换了元素，按当时滚动位置判断
    const b = h.el.getBoundingClientRect()
    return b.bottom > r.top && b.top < r.bottom
  }
  let n = trail.value.length
  while (n) {
    const h = trail.value[n - 1]!
    if (!seen(h)) { h.away = true; break }
    if (!h.away) break
    n--
  }
  if (n < trail.value.length) trail.value = trail.value.slice(0, n)
}
let dropFrame = 0
const onTrailScroll = () => { if (!dropFrame) dropFrame = requestAnimationFrame(() => { dropFrame = 0; dropReturned() }) }
watch(scroller, (el, old) => { old?.removeEventListener('scroll', onTrailScroll); el?.addEventListener('scroll', onTrailScroll, { passive: true }) })
onBeforeUnmount(() => { scroller.value?.removeEventListener('scroll', onTrailScroll); cancelAnimationFrame(dropFrame) })
/** 退回第 i 步的出发点（之后的足迹一并丢掉）：链接回到跳走前在屏幕上的高度 */
function back(i: number) {
  const h = trail.value[i], sc = scroller.value
  if (!h || !sc) return
  trail.value = trail.value.slice(0, i)
  const top = h.el.isConnected ? sc.scrollTop + h.el.getBoundingClientRect().top - sc.getBoundingClientRect().top - h.off : h.scroll
  sc.scrollTo({ top })
  if (h.el.isConnected) { h.el.classList.add('jt-flash'); setTimeout(() => h.el.classList.remove('jt-flash'), 1600) }
}
function jump(id: string) {
  const el = document.getElementById(id)
  el?.closest('details')?.setAttribute('open', '')
  el?.scrollIntoView({ block: 'start' })
}

// 正文里的站内链接（引用、图表、章节）：点了平滑跳转；引用悬停浮出文献
// 自身宽度：窄了收起目录（<760）、对照改上下排（<1000）
const paperEl = ref<HTMLElement | null>(null)
const width = ref(9999)
const sizer = new ResizeObserver(([e]) => { if (e) width.value = e.contentRect.width })
watch(paperEl, (el, old) => { if (old) sizer.unobserve(old); if (el) sizer.observe(el) })
onBeforeUnmount(() => sizer.disconnect())
const lang = computed(() => (mode.value === 'en' ? 'en' : 'zh'))
const other = computed(() => (mode.value === 'en' ? 'zh' : 'en'))

// 高亮笔记：选中正文浮出「高亮 / 笔记 / 引用」，点已有高亮编辑笔记或删除；每人每篇一份，存后端
const HL_URL = () => `/paper-research/papers/${props.paper}/highlights`
const hls = ref<Highlight[]>([])
const highlightsOnly = ref(false)
const contexts = ref(new Set<string>())
/** 阅读设置是相互独立的勾选项，按需出现在正文右键菜单中。链接、图片和选中文字保留浏览器原生菜单。 */
const readMenu = ref<{ x: number; y: number } | null>(null)
const readMenuEl = ref<HTMLElement | null>(null)
async function openReadMenu(e: MouseEvent) {
  const target = e.target as HTMLElement
  // Android can dispatch contextmenu before creating its native long-press
  // selection. Opening/focusing our menu then cancels text selection entirely.
  if (touchSelection() || (e as PointerEvent).pointerType === 'touch' || fromTouch(e)
    || e.shiftKey || hasSel() || target.closest('a, img, input, textarea, button, select, .tbl')) {
    e.stopPropagation() // Preserve the native menu without opening the ancestor workspace menu.
    return
  }
  e.preventDefault(); e.stopPropagation()
  await showReadMenu(e.clientX, e.clientY)
}
async function showReadMenu(x: number, y: number) {
  note.value = null; selBar.value = null; tip.value = null
  readMenu.value = { x: Math.max(8, Math.min(x, window.innerWidth - 196)), y: Math.max(8, Math.min(y, window.innerHeight - 190)) }
  await nextTick()
  readMenuEl.value?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
}
function dismissReadMenu(e: Event) {
  if (!(e.target as Element)?.closest?.('.read-menu')) readMenu.value = null
}
function menuKeys(e: KeyboardEvent) {
  if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
  e.preventDefault()
  const items = [...(readMenuEl.value?.querySelectorAll<HTMLButtonElement>('button:not(:disabled)') ?? [])]
  const i = items.indexOf(document.activeElement as HTMLButtonElement)
  const n = e.key === 'Home' ? 0 : e.key === 'End' ? items.length - 1 : (i + (e.key === 'ArrowUp' ? -1 : 1) + items.length) % items.length
  items[n]?.focus()
}
/** 摘录沿用原块 id；保留所有祖先标题，使正文、目录和跳转共用原文坐标。 */
const excerpts = computed(() => {
  const map = new Map<string, Highlight[]>()
  for (const b of body.value) {
    const hs = hls.value.filter(h => h.block === b.id)
    if (!hs.length) continue
    const texts = new Map(['en', 'zh'].map(l => {
      const html = l === 'en' ? b.en : zhOf(b)
      return [l, new DOMParser().parseFromString(html || '', 'text/html').body.textContent?.replace(/\s+/g, ' ') || '']
    }))
    const offset = (h: Highlight) => {
      const text = texts.get(h.lang) || ''; let pos = -1
      for (let i = 0; i <= h.n; i++) { pos = text.indexOf(h.text, pos + 1); if (pos < 0) return Infinity }
      return pos
    }
    map.set(b.id, hs.sort((a, b) => a.lang.localeCompare(b.lang) || offset(a) - offset(b)))
  }
  return map
})
const excerptIds = computed(() => {
  const ids = new Set<string>(); const stack: Block[] = []
  for (const b of body.value) {
    if (b.t === 'h') {
      while (stack.length && (stack[stack.length - 1]!.level ?? 9) >= (b.level ?? 9)) stack.pop()
      stack.push(b)
    }
    if (excerpts.value.has(b.id)) { ids.add(b.id); for (const h of stack) ids.add(h.id) }
  }
  return ids
})
const shownBody = computed(() => highlightsOnly.value ? body.value.filter(b => b.t === 'title' || excerptIds.value.has(b.id)) : body.value)
async function setHighlightsOnly(on: boolean, target?: string) {
  const sc = scrollerEl()
  const at = target || (sc && topBlock(sc)?.id)
  clearTimeout(posTimer)
  if (on && !highlightsOnly.value) highlightTocOpen.value = new Map()
  highlightsOnly.value = on
  selBar.value = null; note.value = null; qa.value = null; trail.value = []
  window.getSelection()?.removeAllRanges()
  await nextTick()
  const id = at && shownBody.value.some(b => b.id === at) ? at : shownBody.value.find(b => b.t !== 'title')?.id
  if (id) jump(id)
  rulerVer.value++; spy()
}
function expandContext(id: string) {
  contexts.value = new Set(contexts.value).add(id)
  void nextTick(() => rulerVer.value++)
}
watch(() => props.paper, () => { highlightsOnly.value = false; contexts.value = new Set(); hls.value = []; void load() })
/** 目录里的重点分布：每节（含各级小节）里正文被高亮的比例，按字数加权；目录标题按比例深浅打上荧光底色 */
const plain = (h?: string | null) => (h || '').replace(/<[^>]+>/g, '').replace(/&[a-z#0-9]+;/gi, ' ').replace(/\s+/g, '').length
const hlShare = computed(() => {
  const byBlock = new Map<string, Highlight[]>()
  for (const h of hls.value) byBlock.set(h.block, [...(byBlock.get(h.block) ?? []), h])
  const share = new Map<string, [number, number]>() // 标题 id → [被高亮的加权字数, 总字数]
  let head = ''
  for (const b of body.value) {
    if (b.t === 'h') head = b.id
    const w = plain(b.en || b.html)
    if (!head || !w) continue
    const hs = byBlock.get(b.id) ?? []
    // 中英各算各的覆盖率，取高的（只在一种语言里划了重点也算）
    const c = hs.length ? Math.min(1, Math.max(...(['en', 'zh'] as const).map(l => {
      const len = l === 'en' ? plain(b.en || b.html) : plain(b.zh || b.html_zh || b.en)
      return len ? hs.filter(h => h.lang === l).reduce((n, h) => n + h.text.replace(/\s+/g, '').length, 0) / len : 0
    }))) : 0
    for (let id: string | undefined = head; id; id = tocParent.value.get(id)) {
      const v = share.get(id) ?? [0, 0]; share.set(id, [v[0] + c * w, v[1] + w])
    }
  }
  return new Map([...share].map(([id, [a, t]]) => [id, t ? a / t : 0]))
})
/** 目录标题的荧光底色：比例越高越深，一节很少过半，到 50% 就是最深；有一点高亮也能看出来 */
function tocMark(id: string) {
  const r = hlShare.value.get(id) ?? 0
  return r > 0 ? { background: `rgb(250 204 21 / ${(0.1 + 0.9 * Math.min(1, r / 0.5)).toFixed(2)})` } : undefined
}
/** 目录每条一行，放不下的省略号收尾，悬停看全名（有高亮再加一行比例） */
const tocTip = (h: Block) => {
  const r = hlShare.value.get(h.id) ?? 0
  const name = (mode.value === 'en' ? h.en : zhOf(h))?.replace(/<[^>]+>/g, '').trim()
  return [name, r > 0 ? `本节约 ${Math.max(1, Math.round(r * 100))}% 的内容划了高亮` : ''].filter(Boolean).join('\n')
}
const editable = ref(false)
async function loadHls() {
  try {
    const d = (await http.get<{ items: Highlight[]; editable: boolean }>(HL_URL(), { timeout: 30_000 })).data
    hls.value = d.items; editable.value = d.editable
  } catch { hls.value = [] }
}
// 按条存：几个标签同时开着也不会互相覆盖；笔记打字时攒一下再存
const saveTimers = new Map<string, number>()
function saveHl(h: Highlight, delay = 0) {
  clearTimeout(saveTimers.get(h.id))
  saveTimers.set(h.id, window.setTimeout(() => {
    saveTimers.delete(h.id)
    void http.put(`${HL_URL()}/${h.id}`, h, { timeout: 30_000 }).catch(e => { error.value = `高亮没存上：${errorMessage(e)}` })
  }, delay))
}
function paintAll() { const root = paperEl.value; if (!root) return; for (const h of hls.value) paint(root, h); stripe(root) }
/** 滚动条旁概览条：一级章节分隔线 + 各条高亮的位置；高亮重画、换语言后重新量 */
const rulerVer = ref(0)
// 不能放进 paintAll：它在 onUpdated 里调，改计数又触发重渲染，死循环
watch([hls, mode], () => nextTick(() => nextTick(() => rulerVer.value++)), { deep: true })
const rulerSecs = computed(() => toc.value.filter(h => !tocParent.value.has(h.id))
  .map(h => ({ id: h.id, name: (mode.value === 'en' ? h.en : zhOf(h))?.replace(/<[^>]+>/g, '').trim() ?? '' })))
onUpdated(() => nextTick(() => { paintAll(); paintCitations() }))
watch(hls, () => nextTick(paintAll), { deep: true })

const hasSel = () => !!window.getSelection()?.toString()
const fromTouch = (e: MouseEvent) => (e as MouseEvent & { sourceCapabilities?: { firesTouchEvents?: boolean } }).sourceCapabilities?.firesTouchEvents
let lastTouchAt = 0
const touchSelection = () => touch() || Date.now() - lastTouchAt < 2000
function rememberTouch(e: Event) {
  if (e.type.startsWith('touch') || (e as PointerEvent).pointerType === 'touch') lastTouchAt = Date.now()
}
const selBar = ref<{ x: number; y: number; range: Range; mobile: boolean } | null>(null)
const selBarEl = ref<HTMLElement | null>(null)
/** 鼠标拖选以释放点为锚点；无双击、触屏坐标时退回选区边缘。量到工具条真实尺寸后再决定放右下还是翻到左上。 */
async function checkSel(pointer?: { x: number; y: number }) {
  const s = window.getSelection()
  const r = s?.rangeCount && !s.isCollapsed ? s.getRangeAt(0) : null
  const box = r && (r.commonAncestorContainer.nodeType === 1 ? r.commonAncestorContainer as Element : r.commonAncestorContainer.parentElement)
  if (box?.closest('.excerpt')) { selBar.value = null; return }
  if (!r || !box || !paperEl.value?.contains(box) || s!.toString().trim().length < 2) { selBar.value = null; return }
  const rect = r.getBoundingClientRect()
  const anchor = pointer ?? { x: rect.left, y: rect.bottom }
  readMenu.value = null
  selBar.value = { x: anchor.x, y: anchor.y, range: r.cloneRange(), mobile: touchSelection() }
  const bar = selBar.value
  await nextTick()
  if (selBar.value !== bar || !selBarEl.value) return
  const size = selBarEl.value.getBoundingClientRect()
  if (bar.mobile) {
    // Keep the native copy menu and selection handles free. visualViewport
    // also keeps our actions reachable while zoomed or with a keyboard open.
    const vv = window.visualViewport
    const left = vv?.offsetLeft ?? 0, top = vv?.offsetTop ?? 0
    const w = vv?.width ?? window.innerWidth, h = vv?.height ?? window.innerHeight
    selBar.value = { ...bar, x: left + Math.max(8, (w - size.width) / 2), y: top + Math.max(8, h - size.height - 16) }
    return
  }
  const margin = 8, gap = 10
  const maxX = Math.max(margin, window.innerWidth - size.width - margin)
  const maxY = Math.max(margin, window.innerHeight - size.height - margin)
  let x = anchor.x + gap
  let y = anchor.y + gap
  if (x > maxX) x = anchor.x - size.width - gap
  if (y > maxY) y = anchor.y - size.height - gap
  selBar.value = { ...bar, x: Math.max(margin, Math.min(x, maxX)), y: Math.max(margin, Math.min(y, maxY)) }
}
/** 双击选中整句（悬停高亮的那一句），选中后照常弹出引用、高亮条。
 *  在第二次按下时就处理并拦下浏览器的选词：等到 dblclick 再改，浏览器随后又会改回选中的那个词。 */
function onDblDown(e: MouseEvent) {
  if (touchSelection() || fromTouch(e)) return
  if (e.detail !== 2 || e.button !== 0) return
  const t = e.target as HTMLElement
  if (t.closest?.('a, sup, .tip, .sel-bar, .hl-pop, .qa-pop')) return
  // 点在行与行之间的空隙时目标是整段，按落点找最近的那句
  const at = document.caretRangeFromPoint?.(e.clientX, e.clientY)?.startContainer
  const s = t.closest?.('article .s') ?? (at?.nodeType === 1 ? at as Element : at?.parentElement)?.closest('article .s')
  if (!s) return
  e.preventDefault()
  const r = document.createRange()
  r.selectNodeContents(s)
  const sel = window.getSelection()
  sel?.removeAllRanges(); sel?.addRange(r)
  setTimeout(checkSel)
}
function onMouseUp(e: MouseEvent) {
  if ((e.target as HTMLElement).closest?.('.sel-bar, .hl-pop')) return
  clearTimeout(selTimer)
  const pointer = !touch() && e.detail === 1 ? { x: e.clientX, y: e.clientY } : undefined
  setTimeout(() => { void checkSel(pointer) })
}
let selTimer = 0
function onSelChange() { clearTimeout(selTimer); selTimer = window.setTimeout(checkSel, 150) }
function onTouchEnd(e: Event) {
  rememberTouch(e)
  if ((e.target as Element)?.closest?.('.sel-bar, .hl-pop')) return
  onSelChange()
}

const note = ref<{ id: string; x: number; y: number; focus: boolean } | null>(null)
const noteHl = computed(() => hls.value.find(h => h.id === note.value?.id))
function openNote(id: string, focus = false) {
  const m = paperEl.value?.querySelector(`mark[data-hl="${id}"]`)
  if (!m) return
  const r = m.getBoundingClientRect()
  const w = Math.min(360, window.innerWidth - 16)
  note.value = { id, focus, x: Math.max(8, Math.min(r.left, window.innerWidth - w - 8)), y: window.innerHeight - r.bottom > 220 ? r.bottom + 6 : Math.max(8, r.top - 210) }
}
async function mark(withNote: boolean) {
  const bar = selBar.value
  selBar.value = null
  const a = bar && anchorOf(bar.range)
  window.getSelection()?.removeAllRanges()
  if (!a) { error.value = ''; return }
  const h: Highlight = { ...a, id: Math.random().toString(36).slice(2, 10), note: '', created_at: Date.now() / 1000 }
  hls.value = [...hls.value, h]
  saveHl(h)
  await nextTick(); paintAll()
  if (withNote) openNote(h.id, true)
}
function quoteSel() {
  const bar = selBar.value
  selBar.value = null
  if (!bar) return
  const el = bar.range.startContainer.nodeType === 1 ? bar.range.startContainer as Element : bar.range.startContainer.parentElement!
  emit('quote', bar.range.toString().trim(), el)
  window.getSelection()?.removeAllRanges()
}
function setNote(text: string) {
  const h = noteHl.value
  if (!h) return
  h.note = text
  const root = paperEl.value
  if (root) for (const m of root.querySelectorAll(`mark[data-hl="${h.id}"]`)) m.classList.toggle('has-note', !!text)
  saveHl(h, 600)
}
function removeHl() {
  const id = note.value?.id
  if (!id) return
  note.value = null
  if (paperEl.value) { unpaint(paperEl.value, id); stripe(paperEl.value) }
  hls.value = hls.value.filter(h => h.id !== id)
  clearTimeout(saveTimers.get(id))
  void http.delete(`${HL_URL()}/${id}`, { timeout: 30_000 }).catch(e => { error.value = `高亮没删掉：${errorMessage(e)}` })
}
const closeFloats = (e: Event) => {
  if ((e.target as Element)?.closest?.('.hl-pop, .tip')) return
  // 只在正文或其滚动祖先移动时关闭。AI 对话、目录等兄弟面板的滚动不改变正文锚点。
  const root = paperEl.value, target = e.target
  if (!root || !(target instanceof Node) || !(root.contains(target) || target.contains(root))) return
  selBar.value = null; note.value = null; tip.value = null; readMenu.value = null
}
onMounted(() => {
  document.addEventListener('mouseup', onMouseUp); document.addEventListener('selectionchange', onSelChange)
  document.addEventListener('pointerdown', rememberTouch, { capture: true, passive: true })
  document.addEventListener('touchstart', rememberTouch, { capture: true, passive: true })
  document.addEventListener('touchend', onTouchEnd, { passive: true })
  document.addEventListener('scroll', closeFloats, { capture: true, passive: true })
  document.addEventListener('keydown', onEsc)
  document.addEventListener('pointerdown', dismissReadMenu)
})
onBeforeUnmount(() => {
  document.removeEventListener('mouseup', onMouseUp); document.removeEventListener('selectionchange', onSelChange)
  document.removeEventListener('pointerdown', rememberTouch, true)
  document.removeEventListener('touchstart', rememberTouch, true)
  document.removeEventListener('touchend', onTouchEnd)
  document.removeEventListener('scroll', closeFloats, { capture: true })
  document.removeEventListener('keydown', onEsc); clearTimeout(hideTimer)
  document.removeEventListener('pointerdown', dismissReadMenu)
  clearTimeout(selTimer)
  clearTimeout(deferredMetadataTimer)
})
const tip = ref<{ html: string; x: number; y: number; ref?: string; width?: number } | null>(null)
const tipEl = ref<HTMLElement | null>(null)
/** 先量完整内容再定位：优先放在引用上下方，必要时加宽；只有超出整个视口才滚动。 */
async function placeCard(anchor: Element, html: string, key: string) {
  const r = anchor.getBoundingClientRect(), vw = window.innerWidth, vh = window.innerHeight
  const below = vh - r.bottom - 14, above = r.top - 14
  tip.value = { html, ref: key, x: 8, y: 8, width: Math.min(480, vw - 16) }
  const card = tip.value
  await nextTick()
  if (tip.value !== card || !tipEl.value) return
  if (tipEl.value.scrollHeight > Math.max(above, below)) {
    card.width = Math.min(640, vw - 16)
    await nextTick()
    if (tip.value !== card || !tipEl.value) return
  }
  const { width, height } = tipEl.value.getBoundingClientRect()
  card.x = Math.max(8, Math.min(r.left, vw - width - 8))
  const y = height <= below ? r.bottom + 6 : height <= above ? r.top - height - 6 : below >= above ? r.bottom + 6 : r.top - height - 6
  card.y = Math.max(8, Math.min(y, vh - height - 8))
}
/** 文献卡片同维基「页面预览」：离开引用号后停留一会儿，移进卡片就一直留着（可点链接、选文字、滚摘要），移出卡片或按 Esc 才关。 */
let hideTimer = 0
function keepTip() { clearTimeout(hideTimer) }
function hideTipSoon() {
  clearTimeout(hideTimer)
  if (!tip.value?.ref) { tip.value = null; return }
  hideTimer = window.setTimeout(() => { tip.value = null }, 350)
}
const onEsc = (e: KeyboardEvent) => { if (e.key === 'Escape') { tip.value = null; zoom.value = null; if (readMenu.value) { readMenu.value = null; paperEl.value?.querySelector('article')?.focus({ preventScroll: true }) } } }
/** 看大图：插图带上图中文字译文放大；表格里的截图直接放大 */
const zoom = ref<{ src?: string; url?: string; ocr?: ImgOcr | null } | null>(null)
const touch = () => window.matchMedia('(hover: none)').matches
function revealOrOpenRef(a: Element, id: string) {
  const link = refLink(id)
  if (!link) { jump(id); return }
  // 触屏没有悬停：第一次点先弹出简介，再点同一个才打开
  if (touch() && tip.value?.ref !== id) { showRefTip(a, id); return }
  window.open(link, '_blank', 'noopener')
}
function openRef(e: MouseEvent) {
  const a = (e.target as HTMLElement).closest('a[href^="#bib"]')
  const id = a?.getAttribute('href')!.slice(1)
  if (!a || !id) return false
  if (refsLoadedFor !== loadId) {
    e.preventDefault(); e.stopPropagation()
    void ensureRefs().then(() => revealOrOpenRef(a, id))
    return true
  }
  const link = refLink(id)
  if (!link) return false
  e.preventDefault(); e.stopPropagation()
  revealOrOpenRef(a, id)
  return true
}
function onClick(e: MouseEvent) {
  if ((e.target as HTMLElement).closest('.tip')) return
  const hl = (e.target as HTMLElement).closest<HTMLElement>('mark[data-hl]')
  if (hl && !window.getSelection()?.toString()) { e.stopPropagation(); openNote(hl.dataset.hl!); return }
  if (!(e.target as HTMLElement).closest('.hl-pop')) note.value = null
  if (!(e.target as HTMLElement).closest('.qa-pop')) qa.value = null
  if (openRef(e)) return
  const fn = (e.target as HTMLElement).closest<HTMLElement>('sup.fn')
  if (fn) { e.stopPropagation(); showFnTip(fn); return }
  const img = (e.target as HTMLElement).closest<HTMLImageElement>('.tbl img')
  if (img?.src && !img.closest('a')) { zoom.value = { url: img.src }; return }
  if (touch()) tip.value = null
  const a = (e.target as HTMLElement).closest('a')
  const href = a?.getAttribute('href')
  if (href?.startsWith('#')) {
    e.preventDefault(); e.stopPropagation()
    const id = decodeURIComponent(href.slice(1))
    if (a!.closest('article')) hop(a!, id) // 目录点击是有意换位置，不记足迹
    jump(id)
  }
}
// 句子对照：悬停一句，高亮同一块里英文和中文的这一句
let lit: Element[] = []
function lightSentence(t: HTMLElement) {
  const s = t.closest('.s')
  const blk = s?.closest('article > *')
  const next = s && blk ? [...blk.querySelectorAll(`.s[data-s="${s.getAttribute('data-s')}"]`)] : []
  if (next.length === lit.length && next.every((x, i) => x === lit[i])) return
  lit.forEach(x => x.classList.remove('hl'))
  next.forEach(x => x.classList.add('hl'))
  lit = next
}
// 中文表格：悬停一格浮出英文原文
const enCells = new Map<string, Element[]>()
function enCell(id: string, k: string) {
  if (!enCells.has(id)) {
    const html = doc.value?.blocks.find(b => b.id === id)?.html ?? ''
    enCells.set(id, [...new DOMParser().parseFromString(html, 'text/html').querySelectorAll('[data-c]')])
  }
  return enCells.get(id)!.find(c => c.getAttribute('data-c') === k)?.innerHTML
}
function onOver(e: MouseEvent) {
  if ((e.target as HTMLElement).closest('.tip')) return
  lightSentence(e.target as HTMLElement)
  const td = (e.target as HTMLElement).closest('.tbl.zh [data-c]')
  const en = td && enCell(td.closest('figure')!.id, td.getAttribute('data-c')!)
  if (td && en) {
    const r = td.getBoundingClientRect()
    tip.value = { html: en, x: Math.min(r.left, window.innerWidth - 420), y: r.bottom + 4 }
    return
  }
  if (touch()) return  // 触屏的 mouseover 是点击模拟出来的，提示框交给 click 管
  const fn = (e.target as HTMLElement).closest<HTMLElement>('sup.fn')
  if (fn) { keepTip(); showFnTip(fn); return }
  const a = (e.target as HTMLElement).closest('a[href^="#bib"]')
  if (!a) { hideTipSoon(); return }
  keepTip()
  if (tip.value?.ref === a.getAttribute('href')!.slice(1)) return
  showRefTip(a, a.getAttribute('href')!.slice(1))
}
/** 脚注：原文放在 title 里，换成和文献一样的卡片（立刻弹出、网址可点），并去掉浏览器自带的慢提示 */
function showFnTip(fn: HTMLElement) {
  if (fn.title) { fn.dataset.fn = fn.title; fn.removeAttribute('title') }
  const n = fn.textContent?.trim() ?? ''
  const key = `fn:${n}`
  if (tip.value?.ref === key) return
  const esc = (t: string) => t.replace(/[&<>"]/g, c => `&${{ '&': 'amp', '<': 'lt', '>': 'gt', '"': 'quot' }[c]};`)
  const raw = (fn.dataset.fn ?? '').trim().replace(/^[0-9*†‡§¶]+\s+/, '')  // 原文开头重复了一遍脚注号
  const zh = mode.value !== 'en' ? doc.value?.footnotes_zh?.[raw] : undefined
  const fmt = (t: string) => esc(t).replace(/https?:\/\/[^\s<]+[^\s<.,;:)）。，]/g, u => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`)
  const text = zh ? `${fmt(zh)}</div><div class="t-fn t-en">${fmt(raw)}` : fmt(raw)
  void placeCard(fn, `<div class="t-src">脚注 ${esc(n)}</div><div class="t-fn">${text}</div>`, key)
}
function showRefTip(a: Element, id: string) {
  const html = refTip(id)
  if (!html) { tip.value = null; return }
  void placeCard(a, html, id)
  void ensureRefs().then(() => {
    if (tip.value?.ref === id) tip.value = { ...tip.value, html: refTip(id) }
  })
}
</script>

<template>
  <p v-if="error" class="status">论文加载失败：{{ error }}</p>
  <p v-else-if="!doc" class="loading">论文加载中…</p>
  <div v-else ref="paperEl" class="paper" :class="[`m-${mode}`, { 'toc-out': tocTo !== undefined, 'w-narrow': width < 760, 'w-stack': width < 1000, 'attachment-picking': !!attachmentDraft }]" @click="onClick" @click.capture="pickAttachment" @dragover="overAttachment" @drop="dropAttachment" @dragleave="leaveAttachment" @auxclick="e => e.button === 1 && openRef(e)" @mousedown="onDblDown" @mouseover="onOver" @mouseleave="!touch() && hideTipSoon(); lightSentence($event.target as HTMLElement)">
    <div v-if="attachmentDraft || attachments.error.value || attachments.undo.value" class="attachment-bar" role="status">
      <template v-if="attachmentDraft"><span>{{ attachments.busy.value ? '正在保存讲解…' : attachmentDragging ? '拖到目标段落，松手附到正文' : '点击要附到的正文段落' }}</span><button type="button" @click="emit('attachmentDone')">取消</button></template>
      <template v-else-if="attachments.undo.value"><span>已附到正文</span><button type="button" :disabled="attachments.busy.value" @click="attachments.detach(attachments.undo.value.entry, attachments.undo.value.block)">撤销</button><button type="button" aria-label="关闭提示" @click="attachments.undo.value = null">×</button></template>
      <span v-if="attachments.error.value" class="attachment-error">{{ attachments.error.value }}</span>
    </div>
    <ScrollRuler :root="paperEl ?? null" :sections="rulerSecs" :version="rulerVer" />
    <Teleport :to="tocTo || 'body'" :disabled="tocTo === undefined">
      <nav v-if="tocTo !== null" class="toc" :class="{ out: tocTo !== undefined }" @click="tocTo && onClick($event)">
        <div v-for="h in tocShown" :key="h.id" class="ti" :class="{ sub: tocDepth.get(h.id), on: current === h.id }" :style="{ '--d': tocDepth.get(h.id) ?? 0 }">
          <button v-if="hasKids.has(h.id)" class="fold" :class="{ open: isOpen(h.id) }" @click="toggleToc(h.id)">▸</button>
          <a :href="`#${h.id}`" :title="tocTip(h)"><span class="tx" :style="tocMark(h.id)" v-html="mode === 'en' ? h.en : zhOf(h)" /></a>
        </div>
      </nav>
    </Teleport>
    <article tabindex="0" data-context-menu-native @contextmenu="openReadMenu">
      <div class="touch-reading-actions"><button type="button" aria-haspopup="menu" :aria-expanded="!!readMenu" @click.stop="showReadMenu($event.clientX, $event.clientY)">阅读设置</button></div>
      <p v-if="highlightsOnly && !excerpts.size" class="loading">还没有高亮。在全文中选中文字，点击「高亮」即可收藏重点。</p>
      <template v-for="b in shownBody" :key="b.id">
        <header v-if="b.t === 'title'" :id="b.id" class="title">
          <h1 :style="titleAppearance.style" :title="titleAppearance.title" v-html="mode === 'en' ? b.en : zhOf(b)" />
          <p v-if="mode === 'both' && b.zh && b.zh !== b.en" class="sub" :style="titleAppearance.style" v-html="b.en" />
          <PaperHead :meta="meta" :affiliations="doc.affiliations" :author-groups="doc.author_groups" :lang="mode" />
        </header>
        <section v-else-if="highlightsOnly && b.t !== 'h' && !contexts.has(b.id)" :id="b.id" class="excerpt"
          @click="e => !(e.target as HTMLElement).closest('mark, .excerpt-note') && !hasSel() && expandContext(b.id)">
          <template v-for="(h, i) in excerpts.get(b.id)" :key="h.id">
            <span v-if="i" class="excerpt-gap">…</span>
            <mark class="hl" :class="{ 'has-note': h.note }" :data-hl="h.id">{{ h.text }}</mark>
            <p v-if="h.note" class="excerpt-note">{{ h.note }}</p>
          </template>
          <button class="excerpt-expand" title="展开整段" aria-label="展开整段" @click.stop="expandContext(b.id)">⌄</button>
        </section>
        <details v-else-if="b.id === 'bib'" id="bib" class="refs" @click="ensureRefs()">
          <summary><span v-html="mode === 'en' ? b.en : zhOf(b)" />（{{ refs.length }}）</summary>
          <ol>
            <li v-for="r in refs" :id="r.id" :key="r.id" :style="refAppearance(r.id).style" :title="refAppearance(r.id).title">
              <span class="ref-entry" v-html="r.en" />
              <template v-if="mode !== 'en' && refInfo[r.id]?.title_zh"><br><span class="ref-zh">{{ zhTitle(refInfo[r.id]!) }}</span></template>
              <PaperBadges :metrics="refInfo[r.id]?.metrics" small />
              <a v-if="refLink(r.id)" class="ref-open" :href="refLink(r.id)" target="_blank" rel="noopener">{{ refInfo[r.id]?.pdf || refInfo[r.id]?.paper ? '读原文' : '出处' }}</a>
            </li>
          </ol>
        </details>
        <div v-else-if="b.t === 'h'" :id="b.id" class="h" :class="[`l${b.level}`, { 'attachment-target': targetBlock === b.id }]">
          <template v-if="mode === 'both'"><div class="en" data-lang="en" v-html="b.en" /><div class="zh" data-lang="zh" v-html="zhOf(b)" /></template>
          <span v-else :data-lang="lang" v-html="mode === 'en' ? b.en : zhOf(b)" />
        </div>
        <div v-else-if="b.t === 'p'" :id="b.id" class="p" :class="[{ li: b.li, open: opened.has(b.id), asked: threadsAt.has(b.id), same: b.en === zhOf(b), 'attachment-target': targetBlock === b.id }, boxEdge.get(b.id)]"
          @click="e => mode !== 'both' && !(e.target as HTMLElement).closest('a, mark[data-hl], sup.fn') && !hasSel() && toggle(b.id)">
          <template v-if="mode === 'both' && b.en !== zhOf(b)"><div class="en" data-lang="en" v-html="b.en" /><div class="zh" data-lang="zh" v-html="zhOf(b)" /></template>
          <template v-else>
            <div :data-lang="lang" v-html="mode === 'en' ? b.en : zhOf(b)" />
            <div v-if="opened.has(b.id)" class="alt" :data-lang="other" v-html="mode === 'en' ? zhOf(b) : b.en" />
          </template>
          <button v-if="threadsAt.has(b.id)" type="button" class="qa-pin" :title="`这段被引用提问过 ${threadsAt.get(b.id)!.length} 次，点开看问答`" @click.stop="openQa(b.id, $event)">💬<span v-if="threadsAt.get(b.id)!.length > 1">{{ threadsAt.get(b.id)!.length }}</span></button>
        </div>
        <div v-else-if="b.t === 'eq'" :id="b.id" class="eq" v-html="b.html" />
        <figure v-else :id="b.id" class="fig" :class="[{ asked: threadsAt.has(b.id), 'attachment-target': targetBlock === b.id }, boxEdge.get(b.id)]">
          <button v-if="threadsAt.has(b.id)" type="button" class="qa-pin" :title="`这张图表被引用提问过 ${threadsAt.get(b.id)!.length} 次，点开看问答`" @click.stop="openQa(b.id, $event)">💬<span v-if="threadsAt.get(b.id)!.length > 1">{{ threadsAt.get(b.id)!.length }}</span></button>
          <pre v-for="(c, k) in b.codes" :key="`c${k}`" class="code">{{ c }}</pre>
          <div v-if="b.svgs?.length" class="imgs"><div v-for="(g, k) in b.svgs" :key="k" class="svg" v-html="g" /></div>
          <div v-if="b.imgs?.length" class="imgs"><PaperImg v-for="s in b.imgs" :key="s" :src="assetUrl(s)" :ocr="mode === 'en' ? null : b.ocr?.[s]" @click="zoom = { src: assetUrl(s), ocr: b.ocr?.[s] }" /></div>
          <div v-if="b.html && (mode === 'en' || !b.html_zh)" v-auth-imgs class="tbl" v-html="b.html" />
          <div v-else-if="b.html_zh" v-auth-imgs class="tbl zh" v-html="b.html_zh" />
          <figcaption v-if="b.en">
            <template v-if="mode === 'both'"><div class="en"><b>{{ b.tag }}</b> <span data-lang="en" v-html="b.en" /></div><div class="zh"><b>{{ b.tag }}</b> <span data-lang="zh" v-html="zhOf(b)" /></div></template>
            <div v-else><b>{{ b.tag }}</b> <span :data-lang="lang" v-html="mode === 'en' ? b.en : zhOf(b)" /></div>
          </figcaption>
        </figure>
        <PaperExplanation v-for="item in attachments.byBlock.value.get(b.id) ?? []" :key="`${b.id}:${item.id}`" :item="item" :editable="attachments.editable.value" :busy="attachments.busy.value" @detach="attachments.detach(item, b.id)" @save="change => attachments.save(item, change)" @promote="attachments.save(item, { in_faq: true })" @source="source => emit('openSource', source)" />
      </template>
    </article>
    <Teleport to="body">
      <div v-if="readMenu" ref="readMenuEl" class="read-menu" role="menu" aria-label="阅读设置" :style="{ left: `${readMenu.x}px`, top: `${readMenu.y}px` }" @keydown="menuKeys" @contextmenu.prevent>
        <div class="read-menu-label">显示语言</div>
        <button v-for="[l, label] in LANGS" :key="l" role="menuitemcheckbox" :aria-checked="langOn(l)" :disabled="langOn(l) && mode !== 'both'" @click="toggleLang(l)"><span>{{ langOn(l) ? '✓' : '' }}</span>{{ label }}</button>
        <div class="read-menu-separator" role="separator" />
        <button role="menuitemcheckbox" :aria-checked="highlightsOnly" @click="setHighlightsOnly(!highlightsOnly); readMenu = null"><span>{{ highlightsOnly ? '✓' : '' }}</span>只看高亮</button>
      </div>
      <div v-if="zoom" class="paper-zoom" @click="zoom = null">
        <PaperImg v-if="zoom.src" :src="zoom.src" :ocr="mode === 'en' ? null : zoom.ocr" big />
        <img v-else :src="zoom.url" alt="" />
      </div>
    </Teleport>
    <JumpTrail :scroller="scroller" :trail="trail" @back="back" />
    <QaPop v-if="qa && threadsAt.get(qa.id)" :list="threadsAt.get(qa.id)!" :x="qa.x" :y="qa.y" @open="t => { qa = null; emit('openThread', t) }" />
    <div v-if="tip" ref="tipEl" class="tip" :class="{ card: tip.ref }" :style="{ left: `${tip.x}px`, top: `${tip.y}px`, width: tip.width ? `${tip.width}px` : undefined }" @mouseenter="keepTip" @mouseleave="!touch() && hideTipSoon()" v-html="tip.html" />
    <Teleport to="body">
      <div v-if="selBar && (editable || canQuote)" ref="selBarEl" class="sel-bar" :class="{ mobile: selBar.mobile }" :style="{ left: `${selBar.x}px`, top: `${selBar.y}px` }" @pointerdown.prevent @mousedown.prevent>
        <template v-if="editable"><button @click="mark(false)">高亮</button><button @click="mark(true)">笔记</button></template>
        <button v-if="canQuote" @click="quoteSel">引用</button>
      </div>
    </Teleport>
    <div v-if="note && noteHl" class="hl-pop" :style="{ left: `${note.x}px`, top: `${note.y}px` }">
      <textarea
        :value="noteHl.note" rows="4" placeholder="写笔记（自动保存）" :autofocus="note.focus"
        :ref="el => note?.focus && (el as HTMLTextAreaElement | null)?.focus()" @input="setNote(($event.target as HTMLTextAreaElement).value)"
      />
      <div class="hl-acts"><button class="del" @click="removeHl">删除高亮</button><button @click="note = null">完成</button></div>
    </div>
  </div>
</template>

<style scoped>
.attachment-bar{position:sticky;top:0;z-index:15;display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:7px 10px;margin-bottom:10px;border:1px solid #bfdbfe;border-radius:6px;background:#eff6ff;color:#1e40af;font-size:13px;line-height:1.5}.attachment-bar button{font:inherit;border:0;background:transparent;color:#2563eb;cursor:pointer;padding:2px 4px}.attachment-error{color:#b91c1c}.attachment-picking article>.p,.attachment-picking article>.h,.attachment-picking article>figure{cursor:copy;position:relative}.attachment-picking article>.p:hover,.attachment-picking article>.h:hover,.attachment-picking article>figure:hover,.paper article>.attachment-target{outline:2px solid #60a5fa;outline-offset:3px;background:#eff6ff!important}.paper article>.attachment-target::after{content:'放到此段下方';position:absolute;right:0;bottom:-4px;transform:translateY(100%);z-index:12;padding:2px 7px;border-radius:3px;background:#2563eb;color:#fff;font:12px/1.5 sans-serif;pointer-events:none}
.status { color: #b91c1c; }
.loading { color: #8a97a8; }
.paper { display: grid; grid-template-columns: 200px minmax(0, 1fr); gap: 24px; color: #1f2937; }
.toc { position: sticky; top: 8px; align-self: start; max-height: calc(100vh - 24px); overflow-y: auto; font-size: 12.5px; line-height: 1.4; }
.toc .ti { position: relative; display: block; border-left: 2px solid transparent; }
.toc .ti a { display: block; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; padding: 3px 8px 3px calc(18px + var(--d) * 12px); color: #4b5563; text-decoration: none; }
.toc .ti.sub a { color: #6b7280; }
.toc .ti .tx { border-radius: 2px; -webkit-box-decoration-break: clone; box-decoration-break: clone; }
.toc .ti.on { border-left-color: #2563eb; background: #eff6ff; }
.toc .ti.on a { color: #1d4ed8; }
.toc .fold { position: absolute; left: calc(2px + var(--d, 0) * 12px); top: 3px; width: 14px; padding: 0; border: 0; background: none; color: #9ca3af; font-size: 10px; line-height: 17px; cursor: pointer; transition: transform .12s; }
.fig .imgs :deep(.img), .tbl :deep(img) { cursor: zoom-in; }
.paper-zoom { position: fixed; inset: 0; z-index: 2000; display: flex; align-items: center; justify-content: center; padding: 32px; background: rgb(15 23 42 / 86%); cursor: zoom-out; }
.paper-zoom > img { width: 100%; height: 100%; object-fit: contain; }
.toc .fold.open { transform: rotate(90deg); }
.toc .fold:hover { color: #1f2937; }
.toc a:hover { color: #1d4ed8; }
.read-menu { position: fixed; z-index: 2100; width: 180px; padding: 5px; border: 1px solid #e5e7eb; border-radius: 8px; background: #fff; box-shadow: 0 6px 24px rgb(15 23 42 / 12%); font-size: 13px; color: #374151; }
.read-menu-label { padding: 5px 10px; font-size: 11px; color: #9ca3af; }
.read-menu button { display: flex; align-items: center; gap: 8px; width: 100%; padding: 6px 10px; border: 0; border-radius: 4px; background: transparent; color: inherit; text-align: left; font: inherit; cursor: pointer; }
.read-menu button span { width: 14px; color: #64748b; }
.read-menu button:hover, .read-menu button:focus-visible { background: #f1f5f9; outline: none; }
.read-menu button:disabled { cursor: default; }
.read-menu-separator { height: 1px; margin: 5px 4px; background: #e5e7eb; }
article:focus-visible { outline: 1px solid #cbd5e1; outline-offset: 4px; }
.touch-reading-actions { display: none; }
.touch-reading-actions button { width: max-content; min-height: 44px; padding: 8px 12px; border: 1px solid #e5e7eb; border-radius: 6px; background: #fff; color: #4b5563; font: inherit; font-size: 13px; }
@media (any-pointer: coarse) { .touch-reading-actions { display: flex; justify-content: flex-end; margin-bottom: 8px; } }
.excerpt { position: relative; margin: 0 0 10px; padding: 4px 24px 4px 0; scroll-margin-top: 12px; overflow-wrap: anywhere; }
.excerpt-gap { margin: 0 8px; color: #9ca3af; }
.excerpt-note { margin: 6px 0; padding-left: 10px; border-left: 2px solid #fbbf24; color: #6b7280; white-space: pre-wrap; font-size: 13px; }
.excerpt-expand { position: absolute; right: 0; top: 4px; width: 24px; height: 26px; padding: 0; border: 0; border-radius: 4px; background: transparent; color: #9ca3af; font-size: 18px; cursor: pointer; opacity: 0; transition: opacity .15s; }
.excerpt:hover .excerpt-expand, .excerpt-expand:focus-visible { opacity: 1; }
.excerpt-expand:hover { background: #f1f5f9; color: #475569; }
@media (hover: none) { .excerpt-expand { opacity: 1; } }
/* 右边留出对话图标的位置；段落、文献、图注里超长网址和单词折行（表格不折，宽表在自己框里横滚），正文不出左右滚动条 */
/* The dock workspace disables selection for dragging; reading text must opt
   back in explicitly, including WebKit's inherited touch selection rule. */
article { max-width: 760px; font-size: 15px; line-height: 1.8; padding-right: 26px; -webkit-user-select: text; user-select: text; }
article .p, article .refs li, article figcaption { overflow-wrap: anywhere; }
.m-both article { max-width: 1240px; }
.m-en article { font-family: Georgia, 'Times New Roman', serif; }
.title { margin: 4px 0 20px; }
.title h1 { margin: 0; font-size: 24px; line-height: 1.4; }
.title .sub { margin: 4px 0 0; color: #6b7280; font-size: 14px; }
.h { margin: 26px 0 8px; font-weight: 600; scroll-margin-top: 12px; }
.h.l1 { font-size: 20px; }
.h.l2 { font-size: 17px; }
.h.l3 { font-size: 15.5px; }
.h.l4 { margin: 20px 0 6px; font-size: 15px; }
.h, .h.l4 { margin-left: -8px; padding: 0 8px; } /* 和 .p 同宽，对照模式两栏才和正文对齐 */
.h small { margin-left: 10px; color: #9ca3af; font-size: 12.5px; font-weight: 400; }
.m-both .h { align-items: baseline; }
.m-both .h .en { font-size: inherit; font-family: inherit; }
.p { margin: 0 0 10px; padding: 4px 8px; margin-left: -8px; border-radius: 4px; scroll-margin-top: 12px; }
.p.li { padding-left: 26px; position: relative; }
.fig.box .code { margin: 0; background: #fff; }
.p.box, .fig.box { margin: 0; margin-left: -8px; padding: 4px 12px; border: 1.5px solid #c7d2fe; border-block: 0; border-radius: 0; background: #f5f7ff; }
.p.box-top, .fig.box-top { border-top: 1.5px solid #c7d2fe; border-radius: 6px 6px 0 0; padding-top: 8px; }
.p.box-end, .fig.box-end { border-bottom: 1.5px solid #c7d2fe; border-radius: 0 0 6px 6px; padding-bottom: 8px; margin-bottom: 12px; }
.box-top.box-end { border-radius: 6px; }
.p.li::before { content: '•'; position: absolute; left: 12px; color: #9ca3af; }
.m-zh .p, .m-en .p { cursor: pointer; }
.m-zh .p:hover, .m-en .p:hover, .p.open { background: #f8fafc; }
.alt { margin-top: 6px; padding-top: 6px; border-top: 1px dashed #d1d5db; color: #6b7280; font-size: 13.5px; }
.m-zh .alt { font-family: Georgia, 'Times New Roman', serif; }
/* 对照：每块一行，左英右中 */
.m-both .h, .m-both .p, .m-both figcaption { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 28px; }
.m-both .p.same { display: block; }
.m-both .en { color: #4b5563; font-family: Georgia, 'Times New Roman', serif; font-size: 14.5px; }
.m-both .p:hover { background: #f8fafc; }
.m-both .p:hover .en, .m-both .p:hover .zh { color: #111827; }
.eq { overflow-x: auto; margin: 8px 0 14px; text-align: center; }
.fig { margin: 18px 0 22px; scroll-margin-top: 12px; }
/* 被引用提问过的块：右上角对话图标，悬在正文右缘外 */
.p.asked, .fig.asked { position: relative; }
.qa-pin { position: absolute; top: 2px; right: -24px; display: flex; align-items: center; gap: 1px; padding: 1px 3px; border: 1px solid #fcd9a8; border-radius: 10px; background: #fff7ed;
  font-size: 12px; line-height: 16px; color: #b45309; cursor: pointer; }
.qa-pin:hover { background: #ffedd5; border-color: #fb923c; }
.qa-pin span { font-size: 11px; font-weight: 600; }
.imgs { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
/* arXiv 内嵌的 pgfplots / TikZ 矢量图：按栏宽等比缩小，图里文字照原样 */
.svg { max-width: 100%; overflow-x: auto; font-family: 'Times New Roman', Times, serif; font-size: 10pt; line-height: 1.2; }
.svg :deep(svg) { max-width: 100%; height: auto; }
.code { margin: 0 0 6px; padding: 8px 12px; overflow-x: auto; border: 1px solid #e5e7eb; border-radius: 6px; background: #f9fafb; color: #1f2937; font: 12.5px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; white-space: pre-wrap; overflow-wrap: anywhere; text-align: left; }
.svg :deep(foreignObject) { overflow: visible; }
.svg :deep(.ltx_foreignobject_container), .svg :deep(.ltx_foreignobject_content) { display: block; white-space: nowrap; } /* 图例等短标签折行会叠到下一行 */
.paper :deep(.s.hl) { background: #fde68a; border-radius: 2px; }
.tbl { overflow-x: auto; font-size: 12.5px; line-height: 1.45; }
figcaption { margin-top: 8px; color: #4b5563; font-size: 13.5px; line-height: 1.7; }
.refs { margin-top: 24px; font-size: 13px; line-height: 1.6; color: #4b5563; }
.refs summary { cursor: pointer; font-size: 17px; font-weight: 600; color: #1f2937; }
.refs li { margin: 4px 0; scroll-margin-top: 12px; }
.ref-zh { color: #1f2937; }
.ref-open { margin-left: 8px; font-size: 12px; }
.tip :deep(.t-en) { color: #6b7280; }
.tip :deep(.t-src) { margin-top: 2px; color: #6b7280; font-size: 12px; }
.tip :deep(.t-abs) { margin-top: 6px; color: #374151; }
.tip :deep(.t-open) { margin-top: 6px; color: #2563eb; font-size: 12px; }
.tip :deep(.t-open a) { display: inline-block; padding: 4px 0; color: #2563eb; font-size: 14px; }
@media (hover: none) { .tip { pointer-events: auto; } }
.tip.card { pointer-events: auto; }
.tip { position: fixed; z-index: 20; max-width: min(640px, calc(100vw - 16px)); max-height: calc(100vh - 16px); overflow-y: auto; overflow-wrap: anywhere; box-sizing: border-box; padding: 8px 10px; border: 1px solid #e5e7eb; border-radius: 6px; background: #fff; box-shadow: 0 6px 18px rgb(0 0 0 / 12%); font-size: 12.5px; line-height: 1.55; pointer-events: none; }
article :deep(mark.hl) { padding: 0; border-radius: 2px; background: #fde68a; color: inherit; cursor: pointer; }
article :deep(.jt-flash) { border-radius: 3px; animation: jt-flash 1.6s ease-out; }
@keyframes jt-flash { 0%, 40% { background: #fdba74; box-shadow: 0 0 0 3px #fdba74; } 100% { background: transparent; box-shadow: 0 0 0 3px transparent; } }
article :deep(mark.hl.alt) { background: #bbf7d0; }
article :deep(mark.hl.has-note) { border-bottom: 2px solid #f59e0b; }
.sel-bar { position: fixed; z-index: 30; display: flex; width: max-content; max-width: calc(100vw - 16px); overflow: hidden; border-radius: 6px; background: #1f2937; box-shadow: 0 2px 8px rgb(0 0 0 / 20%); white-space: nowrap; }
.sel-bar button { padding: 5px 12px; border: 0; background: none; color: #fff; font-size: 13px; cursor: pointer; touch-action: manipulation; }
.sel-bar button + button { border-left: 1px solid #4b5563; }
.sel-bar button:hover { background: #374151; }
.sel-bar.mobile button { min-height: 44px; padding: 8px 18px; }
.hl-pop { position: fixed; z-index: 30; display: flex; flex-direction: column; gap: 6px; width: min(360px, calc(100vw - 16px)); box-sizing: border-box; padding: 8px; border: 1px solid #e5e7eb; border-radius: 8px; background: #fff; box-shadow: 0 6px 18px rgb(0 0 0 / 12%); }
.hl-pop textarea { box-sizing: border-box; width: 100%; padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 6px; font: inherit; font-size: 13.5px; line-height: 1.55; resize: vertical; }
.hl-acts { display: flex; justify-content: space-between; }
.hl-acts button { padding: 3px 10px; border: 1px solid #d1d5db; border-radius: 4px; background: #fff; color: #374151; font-size: 12.5px; cursor: pointer; }
.hl-acts .del { border-color: transparent; color: #b91c1c; }
article :deep(a) { color: #2563eb; text-decoration: none; }
article :deep(a:hover) { text-decoration: underline; }
article :deep(sup.fn) { padding: 0 2px; color: #2563eb; cursor: pointer; }
.tip :deep(.t-fn) { margin-top: 2px; color: #374151; font-size: 13px; overflow-wrap: anywhere; }
.tip :deep(.t-fn a) { color: #2563eb; }
.tip :deep(.t-fn.t-en) { color: #6b7280; font-size: 12.5px; }
article :deep(math) { font-size: 1.05em; }
/* arXiv verbatim 行组：保留原始缩进，窄栏自然折行，代码保持原文。 */
article :deep(code.verbatim-block) { display: block; margin: 8px 0; padding: 10px 12px; border: 1px solid #e5e7eb; border-radius: 6px; background: #f9fafb; color: #1f2937; font: 13px/1.6 ui-monospace, Consolas, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }
.tbl :deep(table) { margin: 0 auto; border-collapse: collapse; }
.tbl :deep(td), .tbl :deep(th) { padding: 3px 8px; }
.tbl.zh :deep([data-c]:hover) { background: #fef3c7; }
.tbl :deep(img) { max-width: 240px; height: auto; min-height: 40px; }
.tbl :deep(.ltx_border_t), .tbl :deep(.ltx_border_tt) { border-top: 1px solid #374151; }
.tbl :deep(.ltx_border_b), .tbl :deep(.ltx_border_bb) { border-bottom: 1px solid #374151; }
.tbl :deep(.ltx_border_r) { border-right: 1px solid #d1d5db; }
.tbl :deep(.ltx_border_l) { border-left: 1px solid #d1d5db; }
.tbl :deep(.ltx_align_left) { text-align: left; }
.tbl :deep(.ltx_align_center) { text-align: center; }
.tbl :deep(.ltx_align_right) { text-align: right; }
.tbl :deep(.ltx_font_bold) { font-weight: 600; }
/* 按自身实际宽度排版（ResizeObserver 量，见 width）：放在两栏、抽屉、手机里都适用 */
.paper.w-narrow, .paper.toc-out { grid-template-columns: minmax(0, 1fr); }
/* 传送进工作台「目录」面板：面板自己滚 */
.toc.out { position: static; max-height: none; padding: 6px 0; overflow: visible; }
.w-narrow .toc { position: static; max-height: none; }
.w-narrow .toc .ti { display: none; }
.w-stack.m-both .h, .w-stack.m-both .p, .w-stack.m-both figcaption { grid-template-columns: minmax(0, 1fr); gap: 4px; }
.w-stack.m-both .zh { order: -1; }
</style>

<style scoped>
.refs .ref-entry :deep(a), .tip :deep(.paper-ref-card a) { color: inherit; }
</style>
