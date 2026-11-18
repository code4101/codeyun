import { nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'

import type { OutlineItem } from './OutlineTree.vue'
import { documentHeadings } from './documentHeadings'

/** 正文标题 → 目录大纲：收集标题、按滚动位置高亮当前标题、点击平滑跳转。
 * 用 MutationObserver 跟踪分批渲染和编辑，标题按序号定位。
 * 不是 h1–h6 的标题（如 Word 预览里的段落）用 levelOf / titleOf 给出级别和文字。
 * onCollect 在每次重新收集时先调用（如给表格套列宽）。jumpToTitle 打开后跳到指定标题，标题渲染出来前先挂起。 */
export function useHeadingOutline(docEl: Ref<HTMLElement | undefined>, options: { selector?: string; onCollect?: () => void; levelOf?: (el: HTMLElement) => number; titleOf?: (el: HTMLElement) => string } = {}) {
  const selector = options.selector ?? 'h2, h3, h4'
  const outline = ref<OutlineItem[]>([])
  const activeId = ref('')
  let observer: MutationObserver | null = null
  let pendingTitle = ''

  const headings = () => documentHeadings(docEl.value, selector)
  function collect() {
    options.onCollect?.()
    outline.value = headings().map((el, index) => ({ id: `h-${index}`, title: options.titleOf?.(el) ?? el.textContent?.trim() ?? '', level: options.levelOf?.(el) ?? Number(el.tagName[1]) }))
    const target = pendingTitle && outline.value.find(item => item.title === pendingTitle)
    if (target) {
      pendingTitle = ''
      jump(target.id, 'auto')
    }
    trackActive()
  }
  // 点击目录后的平滑滚动期间不按位置改高亮，滚完停在所点标题（末尾短章节滚不到顶部也不会被改回上一节）
  let jumping = 0
  function trackActive() {
    if (jumping) return
    let active = outline.value[0]?.id ?? ''
    for (const [index, el] of headings().entries()) {
      if (el.getBoundingClientRect().top > 120) break
      active = `h-${index}`
    }
    activeId.value = active
  }
  function jump(id: string, behavior: ScrollBehavior = 'smooth') {
    const target = headings()[Number(id.slice(2))]
    if (!target) return
    activeId.value = id
    window.clearTimeout(jumping)
    jumping = window.setTimeout(endJump, 1500)
    target.scrollIntoView({ behavior, block: 'start' })
  }
  function jumpToTitle(title: string) {
    pendingTitle = title
    void nextTick(collect)
  }
  function endJump() {
    window.clearTimeout(jumping)
    jumping = 0
  }
  function onScrollEnd(event: Event) {
    if (event.target instanceof Element && event.target.closest('.outline')) return
    endJump()
  }
  watch(docEl, (el, _, onCleanup) => {
    observer?.disconnect()
    if (!el) { collect(); return }
    const owner = el.ownerDocument
    if (owner !== document) {
      owner.addEventListener('scroll', trackActive, { capture: true, passive: true })
      owner.addEventListener('scrollend', onScrollEnd, { capture: true, passive: true })
      onCleanup(() => {
        owner.removeEventListener('scroll', trackActive, true)
        owner.removeEventListener('scrollend', onScrollEnd, true)
      })
    }
    observer = new MutationObserver(collect)
    observer.observe(el, { childList: true, subtree: true, characterData: true })
    void nextTick(collect)
  })
  // 滚动容器是布局里的 main，用捕获阶段统一监听
  onMounted(() => {
    document.addEventListener('scroll', trackActive, { capture: true, passive: true })
    document.addEventListener('scrollend', onScrollEnd, { capture: true, passive: true })
  })
  onBeforeUnmount(() => {
    observer?.disconnect()
    endJump()
    document.removeEventListener('scroll', trackActive, { capture: true })
    document.removeEventListener('scrollend', onScrollEnd, { capture: true })
  })
  return { outline, activeId, jump, jumpToTitle, collect }
}
