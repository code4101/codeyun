<script setup lang="ts">
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { useHideFeedback } from '@/research/features/feedback/visibility'
import DockWorkspace from '@/components/docking/DockWorkspace.vue'
import { useDockLayout } from '@/components/docking/useDockLayout'
import type { DockTool } from '@/components/docking/dockLayout'
import type { QuoteThread } from './paperThreads'
import type { FaqDraft, FaqSource } from './paperFaq'

/** AI 对话含灵网完整运行时；异步取 chunk，先让论文正文和元信息进入渲染。 */
const PaperChat = defineAsyncComponent(() => import('./PaperChat.vue'))
interface PaperChatHandle {
  available: boolean
  threads: QuoteThread[]
  quote(text: string, el: Element): Promise<void>
  openThread(t: QuoteThread): void
  openSource(source: FaqSource): void
}
import PaperHead, { type PaperMeta } from './PaperHead.vue'
import PaperHtml from './PaperHtml.vue'
/** 只有 PDF 论文才需要 PDF 阅读器；网页版不要为它加载 PDF 运行时。 */
const PaperReader = defineAsyncComponent(() => import('./PaperReader.vue'))
import { toolsFor } from './paperTools'

/** 读论文工作台（论文库 /paper-research/papers/<id> 和榜单论文页共用）：VS Code 式，左「目录」、中间正文自己滚、
 * 右「AI 对话」+ 这篇论文的定制工具（paperTools.ts），开合、宽度、当前工具按浏览器记住。
 * 有网页版的用 PaperHtml 中英对照，只有 PDF 的用 PaperReader 左右对照。refBase：文献页地址前缀（<refBase>/ref/<序号>）。 */
const props = defineProps<{ paper: string; meta?: PaperMeta | null; hasHtml: boolean; title: string; refBase: string }>()

// 右侧已有会话，反馈气泡会压住会话输入框，这里不放
useHideFeedback(computed(() => true))
const WB_KEY = 'computer-use:paper-workbench'
// 工具只声明业务内容；布局、手机浮层与状态保留统一交给共享工作台。
const extraTools = toolsFor(props.paper)
const tools: DockTool[] = [
  ...(props.hasHtml ? [{ id: 'toc', title: '目录', icon: 'outline', position: 'left', open: window.innerWidth >= 1400 } as DockTool] : []),
  { id: 'chat', title: 'AI 对话', icon: 'chat', position: 'right', open: window.innerWidth >= 1100 },
  ...extraTools.map(t => ({ id: t.id, title: t.title, icon: t.dockIcon || 'document' as const, position: 'right' as const })),
]
const dock = useDockLayout(`${WB_KEY}:dock`, tools)
// 首次接入共享布局时迁移已有侧栏偏好；旧值保留，便于兼容旧版本。
try {
  if (!localStorage.getItem(`${WB_KEY}:dock`)) {
    const saved = JSON.parse(localStorage.getItem(WB_KEY) || 'null')
    for (const side of ['left', 'right'] as const) {
      const pane = saved?.[side]
      if (!pane) continue
      if (typeof pane.open === 'boolean') dock.state.value.regions[side].active = pane.open
        ? [tools.find(t => t.position === side && t.id === pane.tool)?.id || tools.find(t => t.position === side)?.id].filter((id): id is string => !!id) : []
      const width = typeof pane.ratio === 'number' ? pane.ratio * window.innerWidth : pane.width
      if (typeof width === 'number' && Number.isFinite(width)) dock.resize(side, width)
    }
  }
} catch { /* 无存储或旧值损坏时使用默认布局。 */ }
const dockView = ref<InstanceType<typeof DockWorkspace>>()
const chatOpen = computed({
  get: () => dockView.value?.isToolVisible('chat') ?? false,
  set: v => { if (v) dock.open('chat'); else dock.close('chat') },
})
const chat = ref<PaperChatHandle | null>(null)
const faqDraft = ref<FaqDraft | null>(null)
const attachmentDraft = ref<FaqDraft | null>(null)
const attachmentDragging = ref(false)
function beginAttachment(draft: FaqDraft, dragging: boolean) {
  attachmentDraft.value = draft; attachmentDragging.value = dragging
  if (!dragging && window.innerWidth < 900) dock.close('chat')
}
function endAttachmentDrag() { if (attachmentDragging.value) attachmentDraft.value = null; attachmentDragging.value = false }
function saveFaq(draft: FaqDraft) { faqDraft.value = draft; dock.open('paper-faq') }
const pendingSource = ref<FaqSource | null>(null)
function openFaqSource(source: FaqSource) {
  dock.open('chat')
  if (chat.value?.available) chat.value.openSource(source)
  else pendingSource.value = source
}
watch(() => chat.value?.available, available => {
  if (available && pendingSource.value) { chat.value?.openSource(pendingSource.value); pendingSource.value = null }
})
watch(() => props.paper, () => { faqDraft.value = null; pendingSource.value = null; attachmentDraft.value = null })
/** 对话运行时较重：网页版等正文渲染完再挂；侧栏收起时保持不加载。 */
const articleReady = ref(!props.hasHtml)
const chatReady = ref(false)
/** 对话分包含了灵网运行时；必须等网页正文 ready 后再挂，避免与正文和引用元数据抢首屏带宽。 */
watch([chatOpen, articleReady], ([open, ready]) => { if (open && ready) chatReady.value = true }, { immediate: true })
const tocHost = ref<HTMLElement | null>(null)
const chatHost = ref<HTMLElement | null>(null)
// 只有 PDF 的论文：网页标题用 arXiv 上的论文标题（网页版由 PaperHtml 按显示语言设）
watch(() => props.hasHtml ? '' : props.meta?.title || props.title, t => { if (t) document.title = t }, { immediate: true, flush: 'post' })
</script>

<template>
  <div class="read">
    <DockWorkspace ref="dockView" :dock="dock" content-scroll="hidden">
      <template #content-header>
        <nav v-if="$slots.navigation" class="paper-navigation" aria-label="论文导航"><slot name="navigation" /></nav>
      </template>
      <template #toc><div ref="tocHost" /></template>
      <template #chat><div ref="chatHost" class="chat-host" /></template>
      <template v-for="tool in extraTools" :key="tool.id" #[tool.id]>
        <component v-if="tool.id === 'paper-faq'" :is="tool.component" :paper="paper" :draft="faqDraft" @consumed="faqDraft = null" @open-source="openFaqSource" />
        <component v-else :is="tool.component" :paper="paper" />
      </template>
      <div class="center paper-src">
        <PaperHtml v-if="hasHtml" :paper="paper" :meta="meta" :ref-base="refBase" :can-quote="!!chat?.available" :toc-to="tocHost" :threads="chat?.threads" :attachment-draft="attachmentDraft" :attachment-dragging="attachmentDragging" @attachment-done="attachmentDraft = null" @open-source="openFaqSource" @ready="articleReady = true" @quote="(t, el) => chat?.quote(t, el)" @open-thread="t => chat?.openThread(t)" />
        <template v-else>
          <header v-if="meta" class="pdf-head">
            <h1>{{ meta.title || title }}</h1>
            <PaperHead :meta="meta" />
          </header>
          <PaperReader :paper="paper" :title="title" />
        </template>
      </div>
    </DockWorkspace>
    <PaperChat v-if="chatReady" ref="chat" v-model:open="chatOpen" :paper="paper" scope=".paper-src" :to="chatHost" :can-attach="hasHtml" @save-faq="saveFaq" @attach="beginAttachment" @attach-drag-end="endAttachmentDrag" />
  </div>
</template>

<style scoped>
.read { position: relative; display: flex; flex: 1; min-height: 0; overflow: hidden; background: #fff; }
.paper-navigation { display: flex; align-items: center; min-height: 32px; padding: 0 16px; border-bottom: 1px solid var(--reader-border, #e4e9ef); background: var(--reader-panel, #f7f9fb); font-size: 13px; }
.paper-navigation :slotted(a) { color: var(--reader-link, #2563eb); text-decoration: none; }
.paper-navigation :slotted(a:hover) { text-decoration: underline; }
.center { flex: 1; min-width: 0; min-height: 0; overflow: hidden auto; padding: 12px 16px; }  /* 只竖滚：横向溢出的（宽表、公式）在各自框里横滚 */
.chat-host { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.pdf-head { margin: 0 0 14px; }
.pdf-head h1 { margin: 0; font-size: 22px; line-height: 1.4; }
</style>
