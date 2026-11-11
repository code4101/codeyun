<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Download } from '@element-plus/icons-vue'
import { errorMessage, http } from '@/research/api/http'
import NotesLibrary from '@/research/components/doc-library/NotesLibrary.vue'
import OutlineTree from '@/research/components/doc-library/OutlineTree.vue'
import { useHeadingOutline } from '@/research/components/doc-library/useHeadingOutline'
import ProjectTopNav from '@/research/components/ProjectTopNav.vue'
import RunReplay from './RunReplay.vue'
import BoardsView from './BoardsView.vue'
import CoordsView from './CoordsView.vue'
import TaskList from './TaskList.vue'
import TaskNav from './TaskNav.vue'
import TaskPage from './TaskPage.vue'

/** Computer Use 数据项目页：甲方「Computer use数据采集」需求文档直接预览 Word 原件（docx-preview），右侧目录大纲；原件在项目目录 m2610computeruse/sources。
 * 统计：/stats 题目总表，每道题一行看各模型成绩。
 * 题目：项目目录里的题包和 Harbor 测评记录，左侧题目列表、右侧单题档案；/tasks/<题>（概览）、/tasks/<题>/spec|files|site|checks|runs（题面、题包、仿真站、考点、运行记录）、/tasks/<题>/<job>/<trial>（单次运行回放）。
 * 出题坐标 /coords/<节点>：难点树、场景树和题的覆盖（CoordsView）。
 * 榜单 /boards/<榜>：Computer Use / Browser Use 公开榜单中文版（BoardsView）；/boards/<榜>/paper 站内读该基准的论文；/boards/<榜>/ref/<序号> 读论文的参考文献原文。
 * 思考笔记是 notes 空间 computer-use（backend/standard/data_platform/data/notes/computer-use）。 */
interface Spec { source: string; updated_at: string }

const BASE_PATH = '/paper-research/computer-use'
const VIEWS = [
  { key: 'spec', name: '需求文档' },
  { key: 'stats', name: '统计' },
  { key: 'tasks', name: '题目' },
  { key: 'coords', name: '出题坐标' },
  { key: 'boards', name: '榜单' },
  { key: 'docs', name: '思考笔记' },
] as const

const route = useRoute()
const router = useRouter()
const pathOf = (v: string, section?: string) => `${BASE_PATH}/${v}${section ? `/${encodeURIComponent(section)}` : ''}`
const articleSlug = computed(() => String(route.params.section ?? ''))
const sub = computed(() => String(route.params.sub ?? ''))
const trial = computed(() => String(route.params.trial ?? ''))
const articleAnchor = computed(() => String(route.query.h ?? ''))
const view = computed(() => {
  const v = String(route.params.view ?? '')
  return VIEWS.some(x => x.key === v) ? v : 'spec'
})
const spec = ref<Spec | null>(null)
const error = ref('')
// Word 原件要带登录态取，预览和下载共用这一份；切到别的 tab 再回来时容器重建，重新渲染
const word = ref<Blob | null>(null)
const docEl = ref<HTMLElement>()
onMounted(async () => {
  try {
    spec.value = (await http.get<Spec>('/paper-research/computer-use')).data
    word.value = (await http.get<Blob>('/paper-research/computer-use/word', { responseType: 'blob' })).data
  } catch (e) { error.value = errorMessage(e) }
})
// Word 页面保留原版宽度，整体缩放到正文栏宽，栏宽变化时重新适配
let fitObserver: ResizeObserver | null = null
function fitWord() {
  const wrapper = docEl.value?.querySelector<HTMLElement>('.docx-wrapper')
  const page = wrapper?.querySelector<HTMLElement>('section.docx')
  if (!wrapper || !page || !docEl.value) return
  wrapper.style.zoom = String(Math.min(1, docEl.value.clientWidth / page.offsetWidth))
}
watch([docEl, word], async ([el, blob]) => {
  fitObserver?.disconnect()
  if (!el || !blob) return
  const { renderAsync } = await import('docx-preview')
  try {
    await renderAsync(blob, el, undefined, { inWrapper: true, ignoreLastRenderedPageBreak: true, breakPages: false })
  } catch (e) { error.value = `Word 预览失败：${errorMessage(e)}`; return }
  numberTailChapters(el)
  // 页边距是打印用的，屏幕上去掉，版心宽度不变
  for (const page of el.querySelectorAll<HTMLElement>('section.docx')) {
    const style = getComputedStyle(page)
    page.style.width = `${page.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)}px`
    page.style.padding = '0'
  }
  fitWord()
  fitObserver = new ResizeObserver(fitWord)
  fitObserver.observe(el)
})
onBeforeUnmount(() => fitObserver?.disconnect())
// 「题目」tab 没选题时打开第一道
function openFirst(name: string) {
  if (view.value === 'tasks' && !articleSlug.value) router.replace(pathOf('tasks', name))
}
function downloadWord() {
  if (!word.value || !spec.value) return
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(word.value), download: spec.value.source })
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 60_000)
}
// 钉钉导出：文档标题和各章是 heading1、小节是 heading2，章节号由 Word 自动编号生成（docx-num-*，不在文字里），大纲按顺序补上。
const text = (el: HTMLElement) => el.textContent?.trim() ?? ''
const numbered = (el: HTMLElement) => /docx-num-/.test(el.className)
const levelOf = (el: HTMLElement) => (/heading1|manual-chapter/.test(el.className) ? 2 : 3)
// 原件末尾「十一、」「十二、」两章是手打章号的 heading2（模板删章后没改）：章号照原文不改（仍是 11、12，不续成 9、10），
// 只把写法对齐前面的阿拉伯数字章号、按章的样式显示；不套自动编号
const CN_DIGIT: Record<string, number> = { 一: 1, 二: 2, 三: 3, 四: 4, 五: 5, 六: 6, 七: 7, 八: 8, 九: 9 }
function cnNumber(t: string) {
  const [tens, ones] = t.includes('十') ? t.split('十') : ['', t]
  return (t.includes('十') ? (CN_DIGIT[tens] ?? 1) * 10 : 0) + (CN_DIGIT[ones] ?? 0)
}
function numberTailChapters(el: HTMLElement) {
  for (const p of el.querySelectorAll<HTMLElement>('p[class*="heading2"]:not([class*="docx-num-"])')) {
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT)
    let node = walker.nextNode()
    while (node && !node.textContent?.trim()) node = walker.nextNode()
    const m = node?.textContent?.match(/^(\s*)([一二三四五六七八九十]+)、/)
    if (!node || !m) continue
    node.textContent = node.textContent!.slice(m[0].length)
    const no = Object.assign(document.createElement('span'), { className: 'chapter-no', textContent: String(cnNumber(m[2])) })
    node.parentNode!.insertBefore(no, node)
    p.classList.add('manual-chapter')
  }
}
let chapter = 0, section = 0
function titleOf(el: HTMLElement) {
  const no = el.querySelector('.chapter-no')?.textContent
  if (no) return `${no} ${text(el).slice(no.length)}`
  if (!numbered(el)) return text(el)
  if (levelOf(el) === 2) { chapter += 1; section = 0; return `${chapter} ${text(el)}` }
  section += 1
  return `${chapter}.${section} ${text(el)}`
}
const { outline, activeId, jump } = useHeadingOutline(docEl, {
  selector: 'p[class*="heading1"][class*="docx-num-"], p[class*="heading2"]',
  onCollect: () => { chapter = 0; section = 0 },
  levelOf,
  titleOf,
})
</script>

<template>
  <main class="computer-use" :class="{ wide: view === 'tasks' || view === 'stats' || /\/(paper|ref\/\d+)$/.test(route.path), fill: /\/(paper|ref\/\d+)$/.test(route.path), docs: view === 'docs' }">
    <ProjectTopNav logo="COMPUTER USE" :views="VIEWS" :active="view" :to="v => `${BASE_PATH}/${v}`">
      <span v-if="spec && view === 'spec'" class="meta" :title="`项目目录 m2610computeruse/sources/${spec.source}`">{{ spec.source }}</span>
    </ProjectTopNav>
    <TaskList v-if="view === 'stats'" />
    <div v-else-if="view === 'tasks'" class="tasks">
      <aside class="task-aside"><TaskNav :active="articleSlug" @loaded="openFirst" /></aside>
      <div class="task-main">
        <RunReplay v-if="articleSlug && sub && trial" :task="articleSlug" :job="sub" :trial="trial" />
        <TaskPage v-else-if="articleSlug" :task="articleSlug" :sub="sub" />
      </div>
    </div>
    <CoordsView v-else-if="view === 'coords'" :node="articleSlug" :task="[route.query.task ?? []].flat().map(String)"
      :form="String(route.query.form ?? '')" />
    <BoardsView v-else-if="view === 'boards'" :board="articleSlug" :sub="sub" :item="trial" />
    <NotesLibrary v-else-if="view === 'docs'" space="computer-use" :slug="articleSlug" :anchor="articleAnchor" :href-of="slug => pathOf('docs', slug)" @open="slug => router.push(pathOf('docs', slug))" />
    <div v-else-if="error" class="status" role="status">加载失败：{{ error }}</div>
    <div v-else-if="spec" class="layout">
      <article class="reader">
        <div class="actions">
          <button type="button" class="download-word" title="下载甲方发来的 Word 原件" @click="downloadWord">
            <el-icon><Download /></el-icon>下载 Word
          </button>
        </div>
        <div ref="docEl" class="word" />
      </article>
      <aside class="aside"><OutlineTree :items="outline" :active-id="activeId" @select="jump" /></aside>
    </div>
  </main>
</template>

<style scoped>
.computer-use { box-sizing: border-box; width: 100%; max-width: 1240px; margin: 0; padding: 8px 16px; color: #111; font-size: 14px; }
.computer-use.wide { max-width: none; }
/* 读论文：整页撑满可视区（外层 el-main 定高自滚），阅读工作台用 flex 填满剩余高度，不用 JS 量高度 */
.computer-use.fill { height: 100%; display: flex; flex-direction: column; }
.computer-use.fill > * { flex-shrink: 0; }
.computer-use.docs { max-width: 1680px; }
.meta { margin-left: auto; color: #a3a3a3; font-size: 12px; }
.status { padding: 24px 0; color: #525252; }
.tasks { display: grid; grid-template-columns: 180px minmax(0, 1fr); gap: 20px; align-items: start; }
.task-aside { position: sticky; top: 12px; max-height: calc(100vh - 24px); overflow-y: auto; margin-top: 12px; }
.task-main { min-width: 0; }
.layout { display: grid; grid-template-columns: minmax(0, 860px) 240px; gap: 24px; margin-top: 14px; align-items: start; }
.aside { position: sticky; top: 12px; }
.reader { position: relative; min-width: 0; }
.actions { position: absolute; z-index: 1; top: 8px; right: 12px; display: flex; gap: 2px; }
.download-word {
  display: inline-flex; align-items: center; gap: 4px; padding: 4px 8px; border: 0; border-radius: 4px;
  background: transparent; color: #8a97a8; font: inherit; font-size: 13px; line-height: 1.4; white-space: nowrap; cursor: pointer;
}
.download-word:hover { color: var(--el-color-primary, #409eff); background: #f0f5ff; }
/* docx-preview 给正文 article 加了 z-index: 1，会盖住右上角的下载按钮；预览自成一层压在按钮下面 */
.word { position: relative; z-index: 0; }
/* Word 页面保留原版式，只去掉预览外框的灰底和页面阴影 */
.word :deep(.docx-wrapper) { padding: 0; background: transparent; align-items: flex-start; }
.word :deep(.docx-wrapper > section.docx) { box-sizing: border-box; width: auto !important; margin: 0; padding: 40px 48px !important; box-shadow: none; }
.word :deep(p[class*="heading"]) { scroll-margin-top: 48px; }
/* 排版对齐笔记 md 编辑器（NoteEditor）：正文 14px/1.75，大标题=h1、章=h2、节=h3；只改显示，不动原件 */
.word :deep(section.docx) { color: #333; font-size: 14px; line-height: 1.75; }
.word :deep(.docx span) { font-size: inherit !important; min-height: 0 !important; font-family: inherit !important; }
/* docx-preview 给每段写死 12pt，字号必须落在段落上才压得住 */
.word :deep(.docx p) { min-height: 0; font-size: 14px; }
.word :deep(p[class*="heading1"]:not([class*="docx-num-"])) { margin: 0 0 16px; font-size: 28px; line-height: 1.5; font-weight: 700; }
.word :deep(p[class*="heading1"][class*="docx-num-"]) {
  margin: 28px 0 10px; padding-bottom: 6px; border-bottom: 1px solid #eceef1; font-size: 21px; line-height: 1.5; font-weight: 700;
}
.word :deep(p.manual-chapter) {
  margin: 28px 0 10px; padding-bottom: 6px; border-bottom: 1px solid #eceef1; font-size: 21px; line-height: 1.5; font-weight: 700;
}
.word :deep(p.manual-chapter .chapter-no) { margin-right: 0.85em; color: #3370ff !important; font-variant-numeric: tabular-nums; }
.word :deep(p[class*="heading2"]:not(.manual-chapter)) { margin: 20px 0 6px; font-size: 16.4px; line-height: 1.6; font-weight: 700; }
.word :deep(p[class*="heading"][class*="docx-num-"]) { display: block; margin-inline-start: 0; text-indent: 0; }
.word :deep(p[class*="heading"][class*="docx-num-"]::before) { margin-right: 0.45em; color: #3370ff; font-variant-numeric: tabular-nums; }
.word :deep(p[class*="heading"][class*="docx-num-"]::before) { white-space: normal; }
/* 填写指引类引用：浅底提示块，连续几段连成一块 */
.word :deep(p[class*="quote"]) {
  margin: 0; padding: 2px 14px; border-left: 3px solid #dfe3e8; background: #f7f8fa; color: #8a919c; font-size: 13px; line-height: 1.75;
}
.word :deep(p:not([class*="quote"]) + p[class*="quote"]) { margin-top: 8px; padding-top: 8px; }
.word :deep(p[class*="quote"]:has(+ p:not([class*="quote"]))) { margin-bottom: 8px; padding-bottom: 8px; }
.word :deep(p[class*="quote"] span) { color: inherit !important; }
/* 列表：符号变浅、缩进收紧，二级以下统一一档 */
.word :deep(p[class*="docx-num-"]:not([class*="heading"])) { margin-inline-start: 1.5em; text-indent: -1.5em; }
.word :deep(p[class*="docx-num-"]:not([class*="heading"]):not([class$="-0"])) { margin-inline-start: 3em; }
.word :deep(p[class*="docx-num-"]:not([class*="heading"])::before) { display: inline-block; width: 1.5em; text-indent: 0; color: #8a97a8; }
.word :deep(p[class*="quote"][class*="docx-num-"]) { margin-inline-start: 0; padding-left: calc(14px + 1.5em); }
/* 表格：铺满、留内边距、首行表头底色 */
.word :deep(.docx table) { width: 100% !important; margin: 8px 0 12px; font-size: 14px; line-height: 1.6; }
.word :deep(.docx table td) { padding: 5px 12px !important; border: 1px solid #e3e6ea !important; }
.word :deep(.docx table tr:first-child td) { background: #f5f6f7; font-weight: 600; }
@media (max-width: 1000px) {
  .layout { grid-template-columns: minmax(0, 1fr); }
  .aside { display: none; }
  .tasks { grid-template-columns: minmax(0, 1fr); }
  .task-aside { position: static; max-height: none; }
}
</style>
