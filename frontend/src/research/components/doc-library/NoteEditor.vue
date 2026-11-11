<script setup lang="ts">
import { Crepe } from '@milkdown/crepe'
import '@milkdown/crepe/theme/common/style.css'
import '@milkdown/crepe/theme/frame.css'
import { editorViewCtx, remarkStringifyOptionsCtx } from '@milkdown/kit/core'
import { hardbreakFilterNodes, headingSchema, wrapInHeadingInputRule } from '@milkdown/kit/preset/commonmark'
import { NodeSelection, Plugin, TextSelection } from '@milkdown/kit/prose/state'
import type { EditorView } from '@milkdown/kit/prose/view'
import { $inputRule, $prose, $remark } from '@milkdown/kit/utils'
import { ElMessage } from 'element-plus'
import { onBeforeUnmount, onMounted, ref } from 'vue'

import { errorMessage, http } from '@/research/api/http'

import { applyTableWidths, enableColumnResize, type TableWidths } from './tableColumns'
import { headingInputRule } from './headingInputRule'
import { normalizeImageCaptions } from './imageCaptions'
import { startImageResize } from './imageResize'

/** 所见即所得的 Markdown 编辑（Milkdown Crepe），资料文档、思考笔记共用。图片上传到服务器，图片块可拖动调整尺寸（比例存在图片 alt 里）。 */
const props = withDefaults(defineProps<{ markdown: string; tableWidths?: TableWidths }>(), { tableWidths: () => ({}) })
// ready 带上编辑器加载后的规范化正文：以它为未修改基准，光打开不会触发保存
const emit = defineEmits<{ change: [markdown: string]; ready: [markdown: string]; widths: [widths: TableWidths] }>()

const root = ref<HTMLElement>()
const pendingImages = ref(0)
const imageTasks = new Set<Promise<void>>()
function trackImages(task: Promise<void>) {
  pendingImages.value++
  imageTasks.add(task)
  void task.finally(() => { imageTasks.delete(task); pendingImages.value-- })
}
async function waitForImages() {
  while (imageTasks.size) await Promise.all([...imageTasks])
}
let crepe: Crepe | null = null
let widths: TableWidths = { ...props.tableWidths }
let stopResize: (() => void) | null = null
let stopImageResize: (() => void) | undefined
function onImageResize(event: PointerEvent) {
  if (!crepe) return
  stopImageResize?.()
  stopImageResize = startImageResize(event, crepe.editor.ctx.get(editorViewCtx), () => emit('change', crepe!.getMarkdown()))
}

interface MdNode { type: string; value?: string; children?: MdNode[] }

// 表格单元格里的换行：Markdown 单元格只能一行，像 Typora 一样存成 <br>，读回来再还原成换行
const brInTableCells = $remark('brInTableCells', () => () => (tree: MdNode) => {
  const walk = (node: MdNode, inCell: boolean) => {
    node.children?.forEach((child, i) => {
      if (inCell && child.type === 'html' && /^<br\s*\/?>$/i.test(child.value ?? '')) node.children![i] = { type: 'break' }
      else walk(child, inCell || child.type === 'tableCell')
    })
  }
  walk(tree, false)
})

// Crepe 点进单元格时会选中整格内容（再点一次才有光标），打字就把整格覆盖了。
// 改成和 Typora 一样：刚点击造成的整格选中，换成点击位置的文字光标
let lastClick: { x: number; y: number; at: number } | null = null
const caretOnCellClick = $prose(() => {
  let view: EditorView | null = null
  return new Plugin({
    view: editorView => {
      view = editorView
      return {}
    },
    appendTransaction: (_trs, _old, state) => {
      const { selection } = state
      if (!view || !lastClick || Date.now() - lastClick.at > 800) return null
      if (!(selection instanceof NodeSelection) || selection.node.type.name !== 'paragraph') return null
      if (!['table_cell', 'table_header'].includes(selection.$from.parent.type.name)) return null
      const { x, y } = lastClick
      lastClick = null
      const start = selection.from + 1
      const end = selection.to - 1
      const hit = view.posAtCoords({ left: x, top: y })?.pos
      const pos = hit !== undefined && hit >= start && hit <= end ? hit : end
      return state.tr.setSelection(TextSelection.create(state.doc, pos))
    },
  })
})
function onMousedown(event: MouseEvent) {
  lastClick = { x: event.clientX, y: event.clientY, at: Date.now() }
}

// 图片先上传再引用：粘贴/拖入时浏览器只给临时的 blob: 地址，刷新就没了
async function uploadImage(file: File) {
  const form = new FormData()
  form.append('file', file)
  const { data } = await http.post<{ url: string }>('/paper-research/reports/images', form)
  return data.url
}
async function insertImages(files: File[], pos?: number) {
  if (!crepe) return
  for (const file of files) {
    try {
      const src = await uploadImage(file)
      const view = crepe.editor.ctx.get(editorViewCtx)
      const type = view.state.schema.nodes['image-block']
      if (!type) return
      const tr = pos === undefined ? view.state.tr.replaceSelectionWith(type.create({ src, ratio: 1 })) : view.state.tr.insert(pos, type.create({ src, ratio: 1 }))
      view.dispatch(tr.scrollIntoView())
      // 不等编辑器的防抖通知，插入完成立即标记正文有修改。
      emit('change', crepe!.getMarkdown())
    } catch (error) {
      ElMessage.error(`图片上传失败：${errorMessage(error)}`)
    }
  }
}
const imageFiles = (list?: FileList | null) => [...(list ?? [])].filter(file => file.type.startsWith('image/'))
async function pasteHtmlImages(html: Document) {
  try {
    for (const img of html.querySelectorAll<HTMLImageElement>('img')) {
      const src = img.getAttribute('src') ?? ''
      if (!/^(blob:|data:image\/)/i.test(src)) continue
      const response = await fetch(src)
      if (!response.ok) throw new Error('剪贴板图片已失效，请重新复制原图')
      const blob = await response.blob()
      img.setAttribute('src', await uploadImage(new File([blob], 'clipboard-image', { type: blob.type })))
    }
    if (!crepe) return
    crepe.editor.ctx.get(editorViewCtx).pasteHTML(html.body.innerHTML)
    emit('change', crepe.getMarkdown())
  } catch (error) {
    ElMessage.error(`图片粘贴失败：${errorMessage(error)}`)
  }
}
function onPaste(event: ClipboardEvent) {
  const files = imageFiles(event.clipboardData?.files)
  // 从网页/编辑器复制的图片可能只有 HTML，没有 clipboardData.files。
  const html = !files.length && event.clipboardData?.getData('text/html')
  const parsed = html ? new DOMParser().parseFromString(html, 'text/html') : null
  const transientImages = parsed && [...parsed.querySelectorAll('img')].some(img => /^(blob:|data:image\/)/i.test(img.getAttribute('src') ?? ''))
  if (!files.length && !transientImages) return
  event.preventDefault()
  event.stopPropagation()
  trackImages(files.length ? insertImages(files) : pasteHtmlImages(parsed!))
}
function onDrop(event: DragEvent) {
  const files = imageFiles(event.dataTransfer?.files)
  if (!files.length || !crepe) return
  event.preventDefault()
  event.stopPropagation()
  const view = crepe.editor.ctx.get(editorViewCtx)
  const at = view.posAtCoords({ left: event.clientX, top: event.clientY })
  // 落点所在块之后插入，避免把图片塞进文字中间
  const $at = at ? view.state.doc.resolve(at.pos) : null
  const pos = $at ? ($at.depth >= 1 ? $at.after(1) : $at.pos) : undefined
  trackImages(insertImages(files, pos))
}

const tableBlocks = () => [...(root.value?.querySelectorAll<HTMLElement>('.milkdown-table-block') ?? [])]
const refreshWidths = () => applyTableWidths(tableBlocks(), widths)

// 单元格里按回车是换行（光标处插入），不跳出表格；输入法组字时的回车留给输入法
function onKeydown(event: KeyboardEvent) {
  if (event.key !== 'Enter' || event.isComposing || event.metaKey || event.ctrlKey || event.altKey || !crepe) return
  const view = crepe.editor.ctx.get(editorViewCtx)
  // 整格选中等情况交给编辑器默认处理，免得把选中内容替换掉
  if (!(view.state.selection instanceof TextSelection)) return
  const { $from } = view.state.selection
  let inCell = false
  for (let depth = $from.depth; depth > 0; depth--) {
    if (['table_cell', 'table_header'].includes($from.node(depth).type.name)) inCell = true
  }
  const hardbreak = view.state.schema.nodes.hardbreak
  if (!inCell || !hardbreak) return
  event.preventDefault()
  event.stopPropagation()
  view.dispatch(view.state.tr.replaceSelectionWith(hardbreak.create()).scrollIntoView())
}

onMounted(async () => {
  crepe = new Crepe({
    root: root.value,
    defaultValue: props.markdown,
    features: { [Crepe.Feature.TopBar]: false, [Crepe.Feature.AI]: false },
    featureConfigs: {
      [Crepe.Feature.Placeholder]: { text: '开始写正文…', mode: 'doc' },
      [Crepe.Feature.ImageBlock]: {
        onUpload: uploadImage,
        blockUploadButton: '上传图片', blockUploadPlaceholderText: '或粘贴图片地址', blockConfirmButton: '确定',
        blockCaptionPlaceholderText: '图片说明',
        inlineUploadButton: '上传', inlineUploadPlaceholderText: '或粘贴图片地址', inlineConfirmButton: '确定',
      },
    },
  })
  // 默认规则会累加已有标题级别；替换为按本次 # 数量直接设置。
  await crepe.editor.remove(wrapInHeadingInputRule)
  crepe.editor
    .config(ctx => {
      ctx.set(hardbreakFilterNodes.key, ['code_block'])
      ctx.update(remarkStringifyOptionsCtx, options => ({
        ...options,
        handlers: {
          ...options.handlers,
          break: (_node: unknown, _parent: unknown, state: { stack: string[] }) => state.stack.includes('tableCell') ? '<br>' : '\\\n',
        },
      }))
    })
    .use(brInTableCells)
    .use($remark('normalizeImageCaptions', () => () => normalizeImageCaptions))
    .use(caretOnCellClick)
    .use($inputRule(ctx => headingInputRule(headingSchema.type(ctx))))
  crepe.on(listener => listener.markdownUpdated((_ctx, markdown) => {
    refreshWidths()
    emit('change', markdown)
  }))
  await crepe.create()
  refreshWidths()
  stopResize = enableColumnResize(root.value!, tableBlocks, () => widths, next => {
    widths = next
    emit('widths', next)
  })
  emit('ready', crepe.getMarkdown())
})
onBeforeUnmount(() => {
  stopImageResize?.()
  stopResize?.()
  void crepe?.destroy()
})

// 内容变更通知有延迟，立即保存时直接取编辑器里的最新正文
defineExpose({ root, pendingImages, waitForImages, getMarkdown: () => crepe?.getMarkdown() })
</script>

<template>
  <div
    ref="root" class="note-editor note-tables"
    @keydown.capture="onKeydown" @mousedown.capture="onMousedown" @paste.capture="onPaste" @drop.capture="onDrop" @pointerdown.capture="onImageResize"
  />
</template>

<style scoped>
.note-editor { min-height: 60vh; }
.note-editor :deep(.milkdown) {
  --crepe-font-title: inherit; --crepe-font-default: inherit; --crepe-base-font-size: 14px; --crepe-color-on-background: #333;
  background: transparent;
}
.note-editor :deep(.milkdown .ProseMirror) { padding: 16px 16px 120px 56px; line-height: 1.75; }
/* 排版对齐只读视图（x-markdown 渲染，基准 14px、标题按浏览器默认比例加粗），点编辑前后字号、间距不跳 */
.note-editor :deep(.milkdown .ProseMirror :is(h1, h2, h3, h4, h5, h6)) { font-weight: 700; line-height: 1.75; padding: 0; }
.note-editor :deep(.milkdown .ProseMirror h1) { font-size: 2em; margin: 0.67em 0; }
.note-editor :deep(.milkdown .ProseMirror h2) { font-size: 1.5em; margin: 0.83em 0; }
.note-editor :deep(.milkdown .ProseMirror h3) { font-size: 1.17em; margin: 1em 0; }
.note-editor :deep(.milkdown .ProseMirror h4) { font-size: 1em; margin: 1.33em 0; }
.note-editor :deep(.milkdown .ProseMirror h5) { font-size: 0.83em; margin: 1.67em 0; }
.note-editor :deep(.milkdown .ProseMirror h6) { font-size: 0.67em; margin: 2.33em 0; }
.note-editor :deep(.milkdown .ProseMirror p) { line-height: 1.75; padding: 0; margin: 1em 0; }
.note-editor :deep(.milkdown .ProseMirror :is(ul, ol)) { margin: 1em 0; padding-left: 16px; }
.note-editor :deep(.milkdown .ProseMirror li p) { margin: 0; }
.note-editor :deep(.milkdown .milkdown-list-item-block li) { gap: 0; }
.note-editor :deep(.milkdown .milkdown-list-item-block li .label-wrapper),
.note-editor :deep(.milkdown .milkdown-list-item-block li .label-wrapper .label) { height: 1.75em; padding: 0; }
.note-editor :deep(.milkdown .ProseMirror blockquote) { margin: 1em 0; padding-left: 40px; }
.note-editor :deep(.milkdown .ProseMirror blockquote::before) { display: none; }
.note-editor :deep(.milkdown .ProseMirror code) {
  color: inherit; background: #eef1f5; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  padding: 1px 5px; display: inline; line-height: inherit;
}
.note-editor :deep(.milkdown .ProseMirror pre code) { padding: 0; background: transparent; }
/* 图片与正文左缘对齐，覆盖 Crepe 图片容器默认的 margin: 0 auto。 */
.note-editor :deep(.milkdown .milkdown-image-block > .image-wrapper) { margin: 0; }
/* 图片说明属于可选编辑操作，不在悬浮图片时展示入口。 */
.note-editor :deep(.milkdown .milkdown-image-block > .image-wrapper > .operation) { display: none; }
.note-editor :deep(.milkdown .milkdown-image-block > .image-wrapper > .image-resize-handle) {
  left: auto; right: -4px; bottom: -4px; transform: none; width: 14px; height: 14px; max-width: none;
  box-sizing: border-box; border-right: 2px solid #708196; border-bottom: 2px solid #708196;
  border-radius: 0 0 3px; background: #ffffffb3; opacity: 0; cursor: nwse-resize; touch-action: none;
}
.note-editor :deep(.milkdown .milkdown-image-block:hover > .image-wrapper > .image-resize-handle) { opacity: 1; }
.note-editor :deep(.milkdown .milkdown-image-block > .image-wrapper img) { min-height: 0; }
/* 只读时不显示的 HTML 注释，编辑时淡化成小字 */
.note-editor :deep(.milkdown .ProseMirror [data-type='html'][data-value^='<!--']) { font-size: 12px; color: #a0aab5; }
/* 没调过列宽的表格按内容自适应、放不下时折行；调过的按所存列宽，太宽就横向滚动 */
.note-editor :deep(.milkdown .milkdown-table-block) { max-width: 100%; overflow-x: auto; }
.note-editor :deep(.milkdown .ProseMirror table) { table-layout: auto; width: auto; max-width: 100%; }
.note-editor :deep(.milkdown .ProseMirror td), .note-editor :deep(.milkdown .ProseMirror th) { min-width: 3em; }
</style>
