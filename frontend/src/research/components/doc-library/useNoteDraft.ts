import { ElMessageBox } from 'element-plus'
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch, type WatchSource } from 'vue'

import { errorMessage } from '@/research/api/http'

/** 在线编辑 Markdown 文章的草稿与保存，资料文档、思考笔记共用：停止输入片刻自动保存，Ctrl/⌘+S 立即保存，
 * 依次保存不并发，离开文章或关页前先存完，存不上时让用户决定是否放弃。
 * 具体怎么存（接口、冲突检查、附带数据）由调用方的 persist 决定，返回保存后的 slug。编辑器组件在模板里标 ref="noteEditor"。 */
export interface NoteEditing { slug: string | null; base: string; session: number }

export function useNoteDraft(options: {
  persist: (slug: string | null, markdown: string) => Promise<string>
  // 正文以外的待存修改（如表格列宽），及其变化来源
  extraDirty?: () => boolean
  extraSources?: WatchSource[]
  hasContent?: () => boolean
}) {
  // session 只在开始编辑时变化：新文章首次保存拿到 slug 后编辑器不重建，光标不丢
  const editing = ref<NoteEditing | null>(null)
  let session = 0
  const draft = ref('')
  const saving = ref(false)
  const saveError = ref('')
  const editor = useTemplateRef<{ getMarkdown: () => string | undefined; pendingImages?: number; waitForImages?: () => Promise<void> }>('noteEditor')
  const uploading = computed(() => !!editor.value?.pendingImages)
  const dirty = computed(() => editing.value !== null && (draft.value !== editing.value.base || !!options.extraDirty?.()))
  const creating = computed(() => editing.value !== null && editing.value.slug === null)
  const AUTOSAVE_DELAY = 1000
  let timer = 0
  let inflight: Promise<boolean> | null = null

  function begin(slug: string | null, markdown: string) {
    window.clearTimeout(timer)
    draft.value = markdown
    saveError.value = ''
    editing.value = { slug, base: markdown, session: ++session }
  }
  function stop() {
    window.clearTimeout(timer)
    editing.value = null
  }
  watch([draft, ...(options.extraSources ?? [])], () => {
    window.clearTimeout(timer)
    if (dirty.value) timer = window.setTimeout(() => void save(), AUTOSAVE_DELAY)
  })

  async function save(): Promise<boolean> {
    window.clearTimeout(timer)
    // 切换文档、手动保存时先等图片上传并插入，避免只保存上传前的正文。
    await editor.value?.waitForImages?.()
    while (inflight) await inflight
    // 内容变更通知有延迟，直接取编辑器里的最新正文
    const latest = editor.value?.getMarkdown()
    if (latest !== undefined) draft.value = latest
    if (!editing.value || !dirty.value) return true
    // 空白新文章不落盘（编辑器把空行存成 <br />，也算空白）
    if (!editing.value.slug && !draft.value.replace(/<br\s*\/?>/gi, '').trim() && !options.hasContent?.()) return true
    const markdown = draft.value
    inflight = (async () => {
      saving.value = true
      try {
        const slug = await options.persist(editing.value!.slug, markdown)
        if (editing.value) editing.value = { ...editing.value, slug, base: markdown }
        saveError.value = ''
        return true
      } catch (error) {
        saveError.value = errorMessage(error)
        return false
      } finally {
        saving.value = false
      }
    })()
    try {
      return await inflight
    } finally {
      inflight = null
    }
  }
  /** 导出时读取编辑器即时内容，也等待尚未完成的图片，避免防抖草稿漏掉最后输入。 */
  async function exportMarkdown(): Promise<string> {
    await editor.value?.waitForImages?.()
    return editor.value?.getMarkdown() ?? draft.value
  }
  async function flush() {
    if (await save()) return true
    try {
      await ElMessageBox.confirm(`保存失败：${saveError.value}。离开会丢失未保存的修改，确定离开吗？`, '未能保存', {
        type: 'warning', confirmButtonText: '离开', cancelButtonText: '留下',
      })
      stop()
      return true
    } catch {
      return false
    }
  }
  // 编辑器加载后的规范化正文作为未修改基准，光打开不会触发保存
  function onEditorReady(markdown: string) {
    if (!editing.value || draft.value !== editing.value.base) return
    editing.value = { ...editing.value, base: markdown }
    draft.value = markdown
  }
  const status = computed(() => uploading.value ? '图片上传中…' : saving.value ? '正在保存…' : saveError.value ? `保存失败：${saveError.value}` : dirty.value ? '有修改，稍后自动保存' : editing.value?.slug ? '已保存' : '')

  function onKeydown(event: KeyboardEvent) {
    if (editing.value && (event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
      event.preventDefault()
      void save()
    }
  }
  function guardUnload(event: BeforeUnloadEvent) {
    if (dirty.value || uploading.value) {
      void save()
      event.preventDefault()
    }
  }
  onMounted(() => {
    window.addEventListener('beforeunload', guardUnload)
    // 编辑器会自己处理按键，在捕获阶段先拦下 Ctrl/⌘+S
    document.addEventListener('keydown', onKeydown, { capture: true })
  })
  onBeforeUnmount(() => {
    if (dirty.value) void save()
    window.clearTimeout(timer)
    window.removeEventListener('beforeunload', guardUnload)
    document.removeEventListener('keydown', onKeydown, { capture: true })
  })

  return { editing, draft, saving, saveError, dirty, creating, status, begin, stop, save, flush, onEditorReady, exportMarkdown }
}
