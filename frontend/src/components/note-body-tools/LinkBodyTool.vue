<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Link } from '@element-plus/icons-vue'
import { readWebArticle, type WebArticleResult } from '@/api/webOutline'
import RichTextDocumentReader from '@/components/rich-text/RichTextDocumentReader.vue'
import type { RichTextDocument } from '@/components/rich-text/document'

const props = defineProps<{
  url: string
  noteTitle?: string
  editable?: boolean
}>()

const emit = defineEmits<{
  edit: []
}>()

const loading = ref(false)
const errorText = ref('')
const article = ref<WebArticleResult | null>(null)
let requestToken = 0

const normalizedTitle = (value: string) => value.normalize('NFKC').replace(/\s+/g, '').toLocaleLowerCase()

function removeDuplicateTitle(content: string, articleTitle: string) {
  const match = content.match(/^\s*#\s+(.+?)\s*#?\s*(?:\r?\n|$)/)
  if (!match) return content
  const heading = normalizedTitle(match[1] ?? '')
  const matchingTitles = [articleTitle, props.noteTitle ?? ''].map(normalizedTitle).filter(Boolean)
  return matchingTitles.includes(heading) ? content.slice(match[0].length).trimStart() : content
}

const readerDocument = computed<RichTextDocument | null>(() => {
  if (!article.value) return null
  return {
    id: article.value.final_url,
    title: article.value.title,
    content: article.value.format === 'markdown'
      ? removeDuplicateTitle(article.value.content, article.value.title)
      : article.value.content,
    format: article.value.format,
    capabilities: { canEdit: false, canAnnotate: false },
  }
})

function readableError(error: unknown) {
  if (error && typeof error === 'object' && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: unknown } } }).response
    if (typeof response?.data?.detail === 'string') return response.data.detail
  }
  return error instanceof Error ? error.message : '公开网页暂时无法读取'
}

async function load() {
  const token = ++requestToken
  loading.value = true
  errorText.value = ''
  try {
    const result = await readWebArticle(props.url)
    if (token === requestToken) article.value = result
  } catch (error) {
    if (token === requestToken) {
      article.value = null
      errorText.value = readableError(error)
    }
  } finally {
    if (token === requestToken) loading.value = false
  }
}

function handleLinkActivate(payload: { href: string; event: MouseEvent }) {
  if (!/^https?:\/\//i.test(payload.href)) return
  payload.event.preventDefault()
  window.open(payload.href, '_blank', 'noopener,noreferrer')
}

watch(() => props.url, () => void load(), { immediate: true })
onBeforeUnmount(() => { requestToken += 1 })
</script>

<template>
  <section class="link-body-tool" aria-label="网页正文工具">
    <header class="tool-bar">
      <span class="tool-name"><el-icon><Link /></el-icon> 网页正文</span>
      <span v-if="article" class="tool-meta">{{ article.title }}</span>
      <span v-else class="tool-meta">{{ loading ? '正在读取…' : '正文未载入' }}</span>
      <div class="tool-actions">
        <button type="button" :disabled="loading" @click="load">{{ loading ? '读取中' : '刷新' }}</button>
        <a :href="url" target="_blank" rel="noopener noreferrer">原文</a>
        <button v-if="editable" type="button" @click="emit('edit')">编辑</button>
      </div>
    </header>

    <p v-if="loading" class="tool-state" role="status">正在提取公开网页正文…</p>
    <div v-else-if="errorText" class="tool-error" role="alert">
      <span>{{ errorText }}</span>
      <button type="button" @click="load">重试</button>
      <a :href="url" target="_blank" rel="noopener noreferrer">打开原网页</a>
    </div>
    <div v-else-if="readerDocument" class="article-sheet">
      <p v-if="article?.truncated" class="truncation-note">正文较长，已显示前 {{ article.content.length.toLocaleString() }} 字。</p>
      <RichTextDocumentReader :document="readerDocument" @link-activate="handleLinkActivate" />
    </div>
    <div class="source-line">
      <span>来源</span>
      <a :href="url" target="_blank" rel="noopener noreferrer">{{ url }}</a>
    </div>
  </section>
</template>

<style scoped>
.link-body-tool{display:flex;flex-direction:column;min-width:0;color:#273447}
.tool-bar{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:8px;min-height:30px;padding:2px 2px 6px;border-bottom:1px solid #edf0f4;background:rgba(255,255,255,.96)}
.tool-name{display:inline-flex;align-items:center;gap:4px;flex:none;font-size:12px;font-weight:600;color:#344256}.tool-meta{min-width:0;overflow:hidden;color:#8a96a8;font-size:11px;text-overflow:ellipsis;white-space:nowrap}.tool-actions{display:flex;align-items:center;gap:2px;margin-left:auto;flex:none}.tool-actions button,.tool-actions a,.tool-error button{border:0;border-radius:3px;background:transparent;padding:4px 6px;color:#526175;font:inherit;font-size:11px;text-decoration:none;cursor:pointer}.tool-actions button:hover,.tool-actions a:hover,.tool-error button:hover{background:#f1f5f9;color:#2368d1}.tool-actions button:disabled{color:#b2bac6;cursor:default}
.tool-state{margin:10px 2px;color:#7d8999;font-size:12px}.tool-error{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:8px 0;border-left:2px solid #e6a23c;background:#fff8eb;padding:7px 9px;color:#77500f;font-size:12px}.tool-error button,.tool-error a{color:#8a5d10;text-decoration:underline}
.article-sheet{box-sizing:border-box;width:min(100%,880px);min-width:0;padding:10px 2px 14px}
.article-sheet :deep(.rich-text-document-reader){font-size:14px;line-height:1.64}.article-sheet :deep(.rich-text-document-reader h1){font-size:22px;margin-bottom:16px}.article-sheet :deep(.rich-text-document-reader h2){font-size:18px;margin:22px 0 8px}.article-sheet :deep(.rich-text-document-reader h3){font-size:15px;margin:16px 0 7px}.article-sheet :deep(.rich-text-document-reader p),.article-sheet :deep(.rich-text-document-reader ul),.article-sheet :deep(.rich-text-document-reader ol),.article-sheet :deep(.rich-text-document-reader pre),.article-sheet :deep(.rich-text-document-reader blockquote),.article-sheet :deep(.rich-text-document-reader figure){margin-bottom:9px}.article-sheet :deep(.rich-text-document-reader pre){padding:9px 11px}.article-sheet :deep(.rich-text-document-reader img){display:block;max-width:100%;height:auto;margin:10px 0}
.truncation-note{margin:0 0 8px;color:#8a6d3b;font-size:11px}.source-line{display:flex;gap:6px;min-width:0;margin-top:6px;padding-top:5px;border-top:1px dashed #edf0f4;color:#98a2b0;font-size:10px}.source-line a{min-width:0;overflow:hidden;color:#7d8999;text-overflow:ellipsis;white-space:nowrap}.source-line a:hover{color:#2368d1}
</style>
