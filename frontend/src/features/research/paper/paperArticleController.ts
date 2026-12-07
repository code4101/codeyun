import { errorMessage, http, readStoredToken } from '@/api/httpErrors'
import type { RouteNavigation } from '@/router/reactRoute'
import { createWorkspaceState } from '@/utils/workspaceState'
import { MESSAGE_ACTION_MIME } from '@/lib/lingnet/chat/messageActions'
import type { ImgOcr } from './PaperImg'
import type { PaperMeta } from './paperMeta'
import { createPaperNavigation, findPaperScroller } from './paperNavigation'
import { squash, type QuoteThread } from './paperThreads'
import { badgesHtml, type PaperMetrics } from './paperBadges'
import { paperAppearance } from './paperAppearance'
import { anchorOf, paint, stripe, unpaint, type Highlight } from './highlights'
import { localizeAuthorNames } from './authorNames'
import { createPaperAttachments } from './paperAttachments'
import { PAPER_KNOWLEDGE_CHANGED, type FaqDraft, type FaqSource } from './paperFaq'

export interface PaperArticleProps {
  paper: string
  meta?: PaperMeta | null
  refBase?: string
  tocTo?: HTMLElement | null
  routePath: string
  navigation: Pick<RouteNavigation, 'resolve' | 'push'>
  canQuote?: boolean
  threads?: QuoteThread[]
  attachmentDraft?: FaqDraft | null
  attachmentDragging?: boolean
  onQuote?: (text: string, element: Element) => void
  onOpenThread?: (thread: QuoteThread) => void
  onReady?: () => void
  onAttachmentDone?: () => void
  onOpenSource?: (source: FaqSource) => void
  isCurrentAccount?: () => boolean
}

export interface PaperBlock {
  id: string; t: 'title' | 'h' | 'p' | 'fig' | 'table' | 'eq' | 'ref'
  en?: string; zh?: string | null; level?: number; li?: boolean; imgs?: string[]; svgs?: string[]; codes?: string[]
  html?: string; html_zh?: string | null; text?: string; ocr?: Record<string, ImgOcr>; tag?: string; box?: string
  pdf?: { pageIndex: number; bbox: unknown }
}
interface RefInfo { n: number; title?: string; title_zh?: string; authors?: string; year?: number; venue?: string; abstract?: string; abstract_zh?: string; url?: string; pdf?: string; paper?: string; metrics?: PaperMetrics | null }
interface Doc { arxiv: string; url: string; affiliations?: string[]; author_groups?: string[]; footnotes_zh?: Record<string, string>; blocks: PaperBlock[] }

type ReaderMouseEvent = Pick<MouseEvent, 'target' | 'currentTarget' | 'altKey' | 'button' | 'clientX' | 'clientY' | 'ctrlKey'
  | 'detail' | 'metaKey' | 'shiftKey' | 'preventDefault' | 'stopPropagation'> & { nativeEvent?: MouseEvent }
type ReaderDragEvent = Pick<DragEvent, 'target' | 'currentTarget' | 'relatedTarget' | 'clientY' | 'dataTransfer'
  | 'preventDefault' | 'stopPropagation'>
type ReaderMenuEvent = Pick<KeyboardEvent, 'key' | 'target' | 'preventDefault'>

/** Article data, selection and reading behavior are independent of the view rendering the blocks. */
export function createPaperArticle(initial: PaperArticleProps) {
  const state = createWorkspaceState()
  const { cell, computed, watch } = state
  const props = cell(initial)
  let request: AbortController | undefined
  let initialToken = ''
  let disposed = false
  const currentRequest = () => request?.signal
  const startup: Array<() => void> = []
  const teardownTasks: Array<() => void> = []
  const committed: Array<() => void> = []
  const listeners = new Set<() => void>()
  let revision = 0
  const onStart = (run: () => void) => startup.push(run)
  const teardown = (run: () => void) => teardownTasks.push(run)
  function invalidate() {
    if (disposed) return
    revision++
    for (const listener of listeners) listener()
  }
  function afterCommit(): Promise<void>
  function afterCommit<T>(callback: () => T): Promise<Awaited<T>>
  function afterCommit<T>(callback?: () => T) {
    const wait = new Promise<void>(resolve => {
      if (disposed) resolve()
      else { committed.push(resolve); invalidate() }
    })
    return callback ? wait.then(() => disposed ? undefined : callback()) : wait
  }
  const attachmentController = createPaperAttachments(initial.paper)
  const attachments = cell(attachmentController.getSnapshot())
  const stopAttachments = attachmentController.subscribe(() => { attachments.value = attachmentController.getSnapshot() })
  const onKnowledgeChanged = (event: Event) => {
    if ((event as CustomEvent).detail === initial.paper) void attachmentController.load()
  }

  const targetBlock = cell('')
  let attachmentScroll = 0
  let attachmentSpeed = 0
  function stopAttachmentScroll() { cancelAnimationFrame(attachmentScroll); attachmentScroll = 0; attachmentSpeed = 0 }
  function attachmentTarget(event: Pick<Event, 'target'>): HTMLElement | null {
    return event.target instanceof Element ? event.target.closest<HTMLElement>('article > .p[id], article > .h[id], article > figure[id]') : null
  }
  async function attachAt(block: string) {
    const draft = props.value.attachmentDraft
    if (!draft || attachments.value.busy) return
    targetBlock.value = ''
    stopAttachmentScroll()
    if (await attachmentController.attach(draft, block)) props.value.onAttachmentDone?.()
  }
  function pickAttachment(event: ReaderMouseEvent) {
    if (!props.value.attachmentDraft || props.value.attachmentDragging) return
    const target = attachmentTarget(event)
    if (!target) return
    event.preventDefault(); event.stopPropagation()
    void attachAt(target.id)
  }
  function scrollForAttachment() {
    attachmentScroll = 0
    if (!props.value.attachmentDraft || !attachmentSpeed) return
    scrollerEl()?.scrollBy(0, attachmentSpeed)
    attachmentScroll = requestAnimationFrame(scrollForAttachment)
  }
  function overAttachment(event: ReaderDragEvent) {
    if (!props.value.attachmentDraft || !event.dataTransfer?.types.includes(MESSAGE_ACTION_MIME)) return
    event.preventDefault(); event.dataTransfer.dropEffect = 'copy'
    targetBlock.value = attachmentTarget(event)?.id || ''
    const box = scrollerEl()?.getBoundingClientRect()
    if (box) {
      attachmentSpeed = event.clientY < box.top + 70 ? -12 : event.clientY > box.bottom - 70 ? 12 : 0
      if (!attachmentScroll && attachmentSpeed) attachmentScroll = requestAnimationFrame(scrollForAttachment)
    }
  }
  function dropAttachment(event: ReaderDragEvent) {
    if (!props.value.attachmentDraft || !event.dataTransfer?.types.includes(MESSAGE_ACTION_MIME)) return
    event.preventDefault(); event.stopPropagation(); stopAttachmentScroll()
    const target = attachmentTarget(event)
    if (target) void attachAt(target.id)
  }
  function leaveAttachment(event: ReaderDragEvent) {
    if (!(event.relatedTarget instanceof Node) || !(event.currentTarget as HTMLElement).contains(event.relatedTarget)) { targetBlock.value = ''; stopAttachmentScroll() }
  }
  function cancelAttachment(event: KeyboardEvent) { if (event.key === 'Escape' && props.value.attachmentDraft) props.value.onAttachmentDone?.() }
  watch(() => props.value.attachmentDraft, value => { if (!value) { targetBlock.value = ''; stopAttachmentScroll() } })
  onStart(() => document.addEventListener('keydown', cancelAttachment))
  teardown(() => { stopAttachmentScroll(); document.removeEventListener('keydown', cancelAttachment) })


  const doc = cell<Doc | null>(null)
  const error = cell('')
  // The title and venue use one classification and publication-year shade.
  const titleAppearance = computed(() => paperAppearance(props.value.meta?.metrics, props.value.meta?.venue, props.value.meta?.published))
  type Mode = 'zh' | 'both' | 'en'
  /** 显示语言：「英文」「中文」两个开关，都开就是对照；至少留一个开着 */
  const LANGS = [['en', '英文'], ['zh', '中文']] as const
  const langOn = (l: 'en' | 'zh') => mode.value === 'both' || mode.value === l
  function toggleLang(l: 'en' | 'zh') {
    if (mode.value === 'both') mode.value = l === 'en' ? 'zh' : 'en'
    else if (mode.value !== l) mode.value = 'both'
  }
  const KEY = 'codeyun.paperReader.mode.zh-default'
  const mode = cell<Mode>((() => { try { return (localStorage.getItem(KEY) as Mode) || 'zh' } catch { return 'zh' } })())
  watch(mode, m => { try { localStorage.setItem(KEY, m) } catch { /* 无痕窗口 */ } })
  const opened = cell(new Set<string>())  // 单语模式下点开了另一种语言的段落
  const toggle = (id: string) => {
    const s = new Set(opened.value)
    if (s.has(id)) s.delete(id); else s.add(id)
    opened.value = s
  }

  const refInfo = cell<Record<string, RefInfo>>({})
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
    const paper = encodeURIComponent(props.value.paper)
    refsPendingFor = id
    refsPromise = http.get<Record<string, RefInfo>>(
      `/paper-research/papers/${paper}/refs`,
      { timeout: 30_000, signal: currentRequest() },
    ).then(r => {
      if (disposed || id !== loadId) return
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
      if (disposed || id !== loadId) return
      void Promise.allSettled([loadHls(), ensureRefs(id)])
    }, 1_000)
  }
  async function load() {
    const id = ++loadId
    const paper = encodeURIComponent(props.value.paper)
    clearTimeout(deferredMetadataTimer)
    refsPendingFor = -1; refsPromise = null
    doc.value = null; error.value = ''; refInfo.value = {}
    try {
      const loaded = (await http.get<Doc>(
        `/paper-research/papers/${paper}/html`,
        { timeout: 30_000, signal: currentRequest() },
      )).data
      if (disposed || id !== loadId) return
      doc.value = loaded
      void afterCommit(() => { navigation.restorePosition(); props.value.onReady?.(); scheduleDeferredMetadata(id) })
    } catch (e) {
      if (!disposed && id === loadId) { error.value = errorMessage(e); props.value.onReady?.() }
    }
  }
  onStart(() => { void load() })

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
  function refLink(id: string) {
    const r = refInfo.value[id]
    if (r?.paper) return props.value.navigation.resolve(`/paper-research/papers/${r.paper}`)
    if (r?.pdf) return props.value.navigation.resolve(`${props.value.refBase ?? props.value.routePath.replace(/\/paper\/?$/, '')}/ref/${r.n}`)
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
    const m = new Map<string, string>(); const stack: PaperBlock[] = []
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
  const tocOpen = cell(new Map<string, boolean>())
  // 高亮模式独立记录手动折叠，默认全部展开，避免影响全文的目录状态。
  const highlightTocOpen = cell(new Map<string, boolean>())
  const isOpen = (id: string) => highlightsOnly.value ? (highlightTocOpen.value.get(id) ?? true) : (tocOpen.value.get(id) ?? currentPath.value.has(id))
  function toggleToc(id: string) {
    const state = highlightsOnly.value ? highlightTocOpen : tocOpen
    state.value = new Map(state.value).set(id, !isOpen(id))
  }
  const tocShown = computed(() => toc.value.filter(h => { if (highlightsOnly.value && !excerptIds.value.has(h.id)) return false; for (let p = tocParent.value.get(h.id); p; p = tocParent.value.get(p)) if (!isOpen(p)) return false; return true }))
  /** 目录缩进按在树里的深度（有的论文标题级别会跳级） */
  const tocDepth = computed(() => { const m = new Map<string, number>(); for (const h of toc.value) { const p = tocParent.value.get(h.id); m.set(h.id, p ? (m.get(p) ?? 0) + 1 : 0) } return m })
  const assetUrl = (src: string) => `/paper-research/papers/${props.value.paper}/html/assets/${src}`
  // 只装饰中文一侧；按元信息更新整批缓存，避免每次渲染反复解析 HTML。
  const localizedZh = computed(() => new Map((doc.value?.blocks ?? []).map(b => [
    b.id, localizeAuthorNames(b.zh || b.en || '', props.value.meta?.people?.authors ?? {}),
  ])))
  const zhOf = (b: PaperBlock) => localizedZh.value.get(b.id) ?? b.zh ?? b.en ?? ''

  // 表格里的图在 html 里是相对地址：改成带登录态取回的本地地址，进入视口才取
  const blobs: string[] = []
  const lazy = new IntersectionObserver(es => es.forEach(async e => {
    if (!e.isIntersecting) return
    const img = e.target as HTMLImageElement
    lazy.unobserve(img)
    try {
      const url = URL.createObjectURL((await http.get<Blob>(assetUrl(img.dataset.src!), { responseType: 'blob', timeout: 30_000, signal: currentRequest() })).data)
      if (disposed || !img.isConnected) { URL.revokeObjectURL(url); return }
      blobs.push(url); img.src = url
    } catch { /* 图缺了就留空 */ }
  }), { rootMargin: '800px 0px' })
  const bindTableImages = (el: HTMLElement) => el.querySelectorAll<HTMLImageElement>('img[src]:not([src^="blob:"])').forEach(img => {
    img.dataset.src = img.getAttribute('src')!
    img.removeAttribute('src'); img.alt = ''
    lazy.observe(img)
  })
  teardown(() => { lazy.disconnect(); blobs.forEach(URL.revokeObjectURL) })

  // 目录高亮当前章节
  const current = cell('')
  // 滚动容器不一定是 window，捕获阶段监听所有滚动
  let spyFrame = 0
  function spy() {
    if (spyFrame) return
    spyFrame = requestAnimationFrame(() => {
      spyFrame = 0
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
  const scrollerEl = () => findPaperScroller(paperEl.value)
  function scrollerTop() { const p = scrollerEl(); return p ? Math.max(0, p.getBoundingClientRect().top) : 0 }
  onStart(() => document.addEventListener('scroll', spy, { capture: true, passive: true }))
  teardown(() => { document.removeEventListener('scroll', spy, { capture: true }); cancelAnimationFrame(spyFrame) })
  // 引用提问：被引用过的原文所在块旁标对话图标（个数），点开看提问和 AI 回复（QaPop）
  const blockText = computed(() => new Map(body.value.map(b => [b.id, squash([b.en, b.zh, b.html, b.html_zh].filter(Boolean).join(''))])))
  const threadsAt = computed(() => {
    const m = new Map<string, QuoteThread[]>()
    for (const t of props.value.threads ?? []) {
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
  const qa = cell<{ id: string; x: number; y: number } | null>(null)
  function openQa(id: string, e: ReaderMouseEvent) {
    const r = (e.currentTarget as HTMLElement).getBoundingClientRect()
    qa.value = qa.value?.id === id ? null : { id, x: Math.max(8, Math.min(r.right - 480, window.innerWidth - 488)), y: Math.max(8, Math.min(r.bottom + 6, window.innerHeight - Math.min(640, window.innerHeight * 0.7) - 8)) }  // 浮层最高 min(70vh, 640)，放不下就往上挪
  }
  const paperEl = cell<HTMLElement | null>(null)
  const navigation = createPaperNavigation(() => paperEl.value,
    () => `codehub.paperPos.${props.value.paper}${highlightsOnly.value ? '.highlights' : ''}`)
  const reading = cell(navigation.getSnapshot())
  const stopNavigation = navigation.subscribe(() => { reading.value = navigation.getSnapshot() })
  onStart(() => document.addEventListener('scroll', navigation.savePosition, { capture: true, passive: true }))
  teardown(() => {
    document.removeEventListener('scroll', navigation.savePosition, { capture: true })
    stopNavigation()
    navigation.dispose()
  })
  const { back, jump } = navigation
  const headText = (id: string) => {
    const heading = toc.value.find(block => block.id === id)
    return heading ? ((mode.value === 'en' ? heading.en : zhOf(heading) || heading.en) || '').replace(/<[^>]+>/g, '') : '开头'
  }
  function hop(anchor: HTMLElement, target: string) {
    navigation.push(anchor, target, headText(current.value), anchor.textContent?.trim() || headText(target))
  }

  // 自身宽度：窄了收起目录（<760）、对照改上下排（<1000）
  const width = cell(9999)
  const sizer = new ResizeObserver(([e]) => { if (e) width.value = e.contentRect.width })
  watch(paperEl, (el, old) => { if (old) sizer.unobserve(old); if (el) sizer.observe(el) })
  teardown(() => sizer.disconnect())
  const lang = computed(() => (mode.value === 'en' ? 'en' : 'zh'))
  const other = computed(() => (mode.value === 'en' ? 'zh' : 'en'))

  // 高亮笔记：选中正文浮出「高亮 / 笔记 / 引用」，点已有高亮编辑笔记或删除；每人每篇一份，存后端
  const HL_URL = () => `/paper-research/papers/${props.value.paper}/highlights`
  const hls = cell<Highlight[]>([])
  const highlightsOnly = cell(false)
  const contexts = cell(new Set<string>())
  /** 阅读设置是相互独立的勾选项，按需出现在正文右键菜单中。链接、图片和选中文字保留浏览器原生菜单。 */
  const readMenu = cell<{ x: number; y: number } | null>(null)
  const readMenuEl = cell<HTMLElement | null>(null)
  async function openReadMenu(e: ReaderMouseEvent) {
    const target = e.target as HTMLElement
    // Android can dispatch contextmenu before creating its native long-press
    // selection. Opening/focusing our menu then cancels text selection entirely.
    if (touchSelection() || ((e.nativeEvent ?? e) as PointerEvent).pointerType === 'touch' || fromTouch(e)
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
    await afterCommit()
    readMenuEl.value?.querySelector<HTMLButtonElement>('button:not(:disabled)')?.focus({ preventScroll: true })
  }
  function dismissReadMenu(e: Event) {
    if (!(e.target as Element)?.closest?.('.read-menu')) readMenu.value = null
  }
  function menuKeys(e: ReaderMenuEvent) {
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
    const ids = new Set<string>(); const stack: PaperBlock[] = []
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
    const at = target || (sc && navigation.topBlock(sc)?.id)
    navigation.cancelPosition()
    if (on && !highlightsOnly.value) highlightTocOpen.value = new Map()
    highlightsOnly.value = on
    selBar.value = null; note.value = null; qa.value = null; navigation.clearTrail()
    window.getSelection()?.removeAllRanges()
    await afterCommit()
    const id = at && shownBody.value.some(b => b.id === at) ? at : shownBody.value.find(b => b.t !== 'title')?.id
    if (id) jump(id)
    rulerVer.value++; spy()
  }
  function expandContext(id: string) {
    contexts.value = new Set(contexts.value).add(id)
    void afterCommit(() => rulerVer.value++)
  }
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
  const tocTip = (h: PaperBlock) => {
    const r = hlShare.value.get(h.id) ?? 0
    const name = (mode.value === 'en' ? h.en : zhOf(h))?.replace(/<[^>]+>/g, '').trim()
    return [name, r > 0 ? `本节约 ${Math.max(1, Math.round(r * 100))}% 的内容划了高亮` : ''].filter(Boolean).join('\n')
  }
  const editable = cell(false)
  async function loadHls() {
    try {
      const d = (await http.get<{ items: Highlight[]; editable: boolean }>(HL_URL(), { timeout: 30_000, signal: currentRequest() })).data
      hls.value = d.items; editable.value = d.editable
    } catch { hls.value = [] }
  }
  // 按条存：几个标签同时开着也不会互相覆盖；笔记打字时攒一下再存
  const saveTimers = new Map<string, { timer: number; value: Highlight }>()
  function sameAccount() { return props.value.isCurrentAccount?.() ?? readStoredToken() === initialToken }
  function persistHighlight(value: Highlight) {
    if (!sameAccount()) return
    void http.put(`${HL_URL()}/${encodeURIComponent(value.id)}`, value, { timeout: 30_000 }).catch(cause => {
      if (!disposed && sameAccount()) error.value = `高亮没存上：${errorMessage(cause)}`
    })
  }
  function saveHl(h: Highlight, delay = 0) {
    clearTimeout(saveTimers.get(h.id)?.timer)
    const timer = window.setTimeout(() => {
      saveTimers.delete(h.id)
      persistHighlight(h)
    }, delay)
    saveTimers.set(h.id, { timer, value: h })
  }
  function paintAll() { const root = paperEl.value; if (!root) return; for (const h of hls.value) paint(root, h); stripe(root) }
  /** 滚动条旁概览条：一级章节分隔线 + 各条高亮的位置；高亮重画、换语言后重新量 */
  const rulerVer = cell(0)
  // Only presentation changes advance the ruler version, not the resulting ruler render.
  const rulerSecs = computed(() => toc.value.filter(h => !tocParent.value.has(h.id))
    .map(h => ({ id: h.id, name: (mode.value === 'en' ? h.en : zhOf(h))?.replace(/<[^>]+>/g, '').trim() ?? '' })))

  const hasSel = () => !!window.getSelection()?.toString()
  const fromTouch = (e: ReaderMouseEvent) => ((e.nativeEvent ?? e) as MouseEvent & { sourceCapabilities?: { firesTouchEvents?: boolean } }).sourceCapabilities?.firesTouchEvents
  let lastTouchAt = 0
  const touchSelection = () => touch() || Date.now() - lastTouchAt < 2000
  function rememberTouch(e: Event) {
    if (e.type.startsWith('touch') || (e as PointerEvent).pointerType === 'touch') lastTouchAt = Date.now()
  }
  const selBar = cell<{ x: number; y: number; range: Range; mobile: boolean } | null>(null)
  const selBarEl = cell<HTMLElement | null>(null)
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
    await afterCommit()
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
  function onDblDown(e: ReaderMouseEvent) {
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

  const note = cell<{ id: string; x: number; y: number; focus: boolean } | null>(null)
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
    await afterCommit(); paintAll()
    if (withNote) openNote(h.id, true)
  }
  function quoteSel() {
    const bar = selBar.value
    selBar.value = null
    if (!bar) return
    const el = bar.range.startContainer.nodeType === 1 ? bar.range.startContainer as Element : bar.range.startContainer.parentElement!
    props.value.onQuote?.(bar.range.toString().trim(), el)
    window.getSelection()?.removeAllRanges()
  }
  function setNote(text: string) {
    const h = noteHl.value
    if (!h) return
    const updated = { ...h, note: text }
    hls.value = hls.value.map(row => row.id === h.id ? updated : row)
    const root = paperEl.value
    if (root) for (const m of root.querySelectorAll(`mark[data-hl="${h.id}"]`)) m.classList.toggle('has-note', !!text)
    saveHl(updated, 600)
  }
  function removeHl() {
    const id = note.value?.id
    if (!id) return
    note.value = null
    if (paperEl.value) { unpaint(paperEl.value, id); stripe(paperEl.value) }
    hls.value = hls.value.filter(h => h.id !== id)
    clearTimeout(saveTimers.get(id)?.timer)
    saveTimers.delete(id)
    void http.delete(`${HL_URL()}/${id}`, { timeout: 30_000, signal: currentRequest() }).catch(e => { error.value = `高亮没删掉：${errorMessage(e)}` })
  }
  const closeFloats = (e: Event) => {
    if ((e.target as Element)?.closest?.('.hl-pop, .tip')) return
    // 只在正文或其滚动祖先移动时关闭。AI 对话、目录等兄弟面板的滚动不改变正文锚点。
    const root = paperEl.value, target = e.target
    if (!root || !(target instanceof Node) || !(root.contains(target) || target.contains(root))) return
    selBar.value = null; note.value = null; tip.value = null; readMenu.value = null
  }
  onStart(() => {
    document.addEventListener('mouseup', onMouseUp); document.addEventListener('selectionchange', onSelChange)
    document.addEventListener('pointerdown', rememberTouch, { capture: true, passive: true })
    document.addEventListener('touchstart', rememberTouch, { capture: true, passive: true })
    document.addEventListener('touchend', onTouchEnd, { passive: true })
    document.addEventListener('scroll', closeFloats, { capture: true, passive: true })
    document.addEventListener('keydown', onEsc)
    document.addEventListener('pointerdown', dismissReadMenu)
  })
  teardown(() => {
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
  const tip = cell<{ html: string; x: number; y: number; ref?: string; width?: number } | null>(null)
  const tipEl = cell<HTMLElement | null>(null)
  /** 先量完整内容再定位：优先放在引用上下方，必要时加宽；只有超出整个视口才滚动。 */
  async function placeCard(anchor: Element, html: string, key: string) {
    const r = anchor.getBoundingClientRect(), vw = window.innerWidth, vh = window.innerHeight
    const below = vh - r.bottom - 14, above = r.top - 14
    tip.value = { html, ref: key, x: 8, y: 8, width: Math.min(480, vw - 16) }
    let card = tip.value
    await afterCommit()
    if (tip.value !== card || !tipEl.value) return
    if (tipEl.value.scrollHeight > Math.max(above, below)) {
      tip.value = card = { ...card, width: Math.min(640, vw - 16) }
      await afterCommit()
      if (tip.value !== card || !tipEl.value) return
    }
    const { width, height } = tipEl.value.getBoundingClientRect()
    const x = Math.max(8, Math.min(r.left, vw - width - 8))
    const y = height <= below ? r.bottom + 6 : height <= above ? r.top - height - 6 : below >= above ? r.bottom + 6 : r.top - height - 6
    tip.value = { ...card, x, y: Math.max(8, Math.min(y, vh - height - 8)) }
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
  const zoom = cell<{ src?: string; url?: string; ocr?: ImgOcr | null } | null>(null)
  const touch = () => window.matchMedia('(hover: none)').matches
  function revealOrOpenRef(a: Element, id: string) {
    const link = refLink(id)
    if (!link) { jump(id); return }
    // 触屏没有悬停：第一次点先弹出简介，再点同一个才打开
    if (touch() && tip.value?.ref !== id) { showRefTip(a, id); return }
    window.open(link, '_blank', 'noopener')
  }
  function openRef(e: ReaderMouseEvent) {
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
  function onClick(e: ReaderMouseEvent) {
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
  function onOver(e: ReaderMouseEvent) {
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

  const visibleState = {
    doc, error, titleAppearance, mode, opened, refInfo, refs, boxEdge, hasKids, tocShown, tocDepth, current, qa, paperEl,
    reading, width, lang, other, targetBlock, highlightsOnly, contexts, readMenu, readMenuEl, excerpts, shownBody,
    editable, rulerVer, rulerSecs, selBar, selBarEl, note, noteHl, tip, tipEl, zoom, threadsAt, attachments,
  }
  watch(Object.values(visibleState).map(value => () => value.value), invalidate)
  let previousPresentation: readonly unknown[] = []
  return {
    state: visibleState,
    getSnapshot: () => revision,
    subscribe(listener: () => void) { listeners.add(listener); return () => { listeners.delete(listener) } },
    update(next: PaperArticleProps) { props.value = next },
    start() {
      request = new AbortController()
      initialToken = readStoredToken()
      for (const run of startup) run()
      window.addEventListener(PAPER_KNOWLEDGE_CHANGED, onKnowledgeChanged)
      void attachmentController.load()
    },
    commit() {
      const task = committed.splice(0)
      const presentation = [doc.value, shownBody.value, mode.value, opened.value, localizedZh.value, hls.value, refInfo.value, contexts.value]
      if (presentation.some((value, index) => value !== previousPresentation[index])) {
        previousPresentation = presentation
        const root = paperEl.value
        if (root) for (const table of root.querySelectorAll<HTMLElement>('.tbl')) bindTableImages(table)
        paintAll()
        paintCitations()
        rulerVer.value++
      }
      for (const resolve of task) resolve()
    },
    dispose() {
      disposed = true
      request?.abort()
      for (const run of teardownTasks) run()
      window.removeEventListener(PAPER_KNOWLEDGE_CHANGED, onKnowledgeChanged)
      stopAttachments()
      attachmentController.dispose()
      state.dispose()
      listeners.clear()
      for (const { timer, value } of saveTimers.values()) { clearTimeout(timer); persistHighlight(value) }
      saveTimers.clear()
      for (const resolve of committed.splice(0)) resolve()
    },
    actions: {
      LANGS, langOn, toggleLang, toggle, zhOf, zhTitle, refAppearance, refLink, ensureRefs, isOpen, toggleToc,
      tocMark, tocTip, assetUrl, openQa, back, openReadMenu, showReadMenu, menuKeys, setHighlightsOnly, expandContext,
      hasSel, mark, quoteSel, setNote, removeHl, keepTip, hideTipSoon, touch, openRef, onClick, lightSentence, onOver,
      pickAttachment, overAttachment, dropAttachment, leaveAttachment, onDblDown,
      detach: attachmentController.detach, saveExplanation: attachmentController.save,
    },
  }
}
